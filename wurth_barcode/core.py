"""Scan Würth Elektronik label barcodes in InvenTree (web interface and app)."""

from django.db.models import Q, Value
from django.db.models.functions import Replace
from django.utils.translation import gettext_lazy as _

from plugin import InvenTreePlugin
from plugin.mixins import SettingsMixin, SupplierBarcodeMixin

from . import PLUGIN_DATE, PLUGIN_VERSION, parser

# Company names of Würth Elektronik (with or without the umlaut)
WURTH_NAMES = Q(name__icontains='würth') | Q(name__icontains='wurth') | Q(name__icontains='wuerth')


def _compact(field: str):
    """The field without spaces, for a comparison with the compact order code."""
    return Replace(field, Value(' '), Value(''))


class WurthBarcodePlugin(SupplierBarcodeMixin, SettingsMixin, InvenTreePlugin):
    """Würth Elektronik label barcodes: part lookup and purchase order receiving."""

    NAME = 'WurthBarcodePlugin'
    SLUG = 'wurth-barcode'
    TITLE = 'Würth Elektronik Barcode'
    DESCRIPTION = 'Scan the barcodes of the Würth Elektronik labels (part number, quantity, lot)'
    VERSION = PLUGIN_VERSION
    PUBLISH_DATE = PLUGIN_DATE
    AUTHOR = 'Simone Amadori'
    LICENSE = 'MIT'
    WEBSITE = 'https://github.com/Kamaar/inventree-wurth-barcode'

    MIN_VERSION = '1.0.0'

    DEFAULT_SUPPLIER_NAME = 'Würth Elektronik'

    SETTINGS = {
        'SUPPLIER_ID': {
            'name': _('Supplier'),
            'description': _(
                'Supplier company of the parts bought from Würth Elektronik. '
                'If empty, a supplier whose name contains "Würth" or "Wurth" is used'
            ),
            'model': 'company.company',
            'model_filters': {'is_supplier': True, 'active': True},
        },
        'MANUFACTURER_ID': {
            'name': _('Manufacturer'),
            'description': _(
                'Manufacturer company of the Würth Elektronik parts. '
                'If empty, a manufacturer whose name contains "Würth" or "Wurth" is used'
            ),
            'model': 'company.company',
            'model_filters': {'is_manufacturer': True, 'active': True},
        },
    }

    # ---------------------------------------------------------------- barcode fields

    def extract_barcode_fields(self, barcode_data: str) -> dict[str, str]:
        """Standard InvenTree field names of a Würth label ({} if it is not one)."""
        fields = parser.parse(barcode_data)

        if not fields:
            return {}

        code = fields['1P']
        result = {
            # The Würth order code is also the manufacturer part number
            self.SUPPLIER_PART_NUMBER: code,
            self.MANUFACTURER_PART_NUMBER: code,
        }

        for identifier, name in (
            ('Q', self.QUANTITY),
            ('1T', self.LOT_CODE),
            ('K', self.CUSTOMER_ORDER_NUMBER),
            ('1K', self.SUPPLIER_ORDER_NUMBER),
            ('4L', self.COUNTRY_OF_ORIGIN),
        ):
            if fields.get(identifier):
                result[name] = fields[identifier]

        if date := parser.production_date(fields.get('16D', '')):
            result[self.DATE_CODE] = date

        return result

    # ---------------------------------------------------------------- scans

    def scan(self, barcode_data: str, user, **kwargs):
        """Scan of a barcode (None if it is not a Würth label or nothing matches)."""
        # The plugin object lives as long as the server: the supplier is looked up again for every scan
        self.__dict__.pop('_supplier', None)
        return super().scan(barcode_data, user, **kwargs)

    def scan_receive_item(self, barcode_data: str, user, **kwargs):
        """Receive a purchase order line item from a Würth label.

        Scanned inside a purchase order (web or app), the supplier is the one of the order:
        the supplier part is looked up there, also when it is not the Würth supplier of the
        settings. The lot of the label becomes the batch code of the received stock.
        """
        self.__dict__.pop('_supplier', None)
        order = kwargs.get('purchase_order')

        if kwargs.get('supplier') is None and getattr(order, 'supplier', None) is not None:
            kwargs['supplier'] = order.supplier

        self._receive_supplier = kwargs.get('supplier')
        self._batch_order = order if hasattr(order, 'receive_line_item') else None

        try:
            if self._batch_order is not None:
                self._wrap_batch_code(barcode_data, self._batch_order)

            return super().scan_receive_item(barcode_data, user, **kwargs)
        finally:
            if self._batch_order is not None:
                self._batch_order.__dict__.pop('receive_line_item', None)

            self._receive_supplier = None
            self._batch_order = None

    def _wrap_batch_code(self, barcode_data: str, order):
        """Receive the line of this order with the lot of the label as batch code."""
        fields = parser.parse(barcode_data) or {}
        lot = fields.get('1T')

        if not lot:
            return

        receive = order.receive_line_item

        def receive_with_batch(*args, **kwargs):
            kwargs.setdefault('batch_code', lot)
            return receive(*args, **kwargs)

        # Only on this order object, for this scan
        order.receive_line_item = receive_with_batch

    # ---------------------------------------------------------------- companies

    def _company(self, setting: str, **flags):
        """The company selected in a setting, or the only active one named as Würth (saved in the setting).

        A selected company which was deleted or deactivated is ignored: the lookup by name is done again.
        """
        from company.models import Company

        if pk := self.get_setting(setting):
            company = Company.objects.filter(pk=pk, active=True).first()

            if company is not None:
                return company

            # The selected company was deleted or deactivated: look it up again by name

        companies = list(Company.objects.filter(WURTH_NAMES, active=True, **flags)[:2])

        if len(companies) != 1:
            return None

        self.set_setting(setting, companies[0].pk)
        return companies[0]

    def get_supplier(self, cache: bool = False):
        """The Würth Elektronik supplier (SUPPLIER_ID, or found by name)."""
        if cache and hasattr(self, '_supplier'):
            return self._supplier

        supplier = self._company('SUPPLIER_ID', is_supplier=True)

        if cache:
            self._supplier = supplier

        return supplier

    def get_manufacturer(self):
        """The Würth Elektronik manufacturer (MANUFACTURER_ID, or found by name)."""
        return self._company('MANUFACTURER_ID', is_manufacturer=True)

    # ---------------------------------------------------------------- lookups

    def _manufacturer_parts(self):
        """Manufacturer parts with the order code as MPN (spaces ignored)."""
        from company.models import ManufacturerPart

        code = self.manufacturer_part_number

        if not code:
            return ManufacturerPart.objects.none()

        return ManufacturerPart.objects.annotate(mpn_compact=_compact('MPN')).filter(mpn_compact=code)

    def get_manufacturer_part(self):
        """The Würth manufacturer part of the label (unique match required)."""
        parts = self._manufacturer_parts()
        companies = [c for c in (self.get_manufacturer(), self.get_supplier(cache=True)) if c is not None]

        if companies:
            narrowed = parts.filter(manufacturer__in=companies)

            if narrowed.count() == 1:
                return narrowed.first()

        # The order codes are long numbers: a unique MPN is the Würth part
        if parts.count() == 1:
            return parts.first()

        return None

    def get_supplier_part(self):
        """The supplier part of the Würth supplier (or of the order being received).

        By SKU, otherwise by the MPN of its manufacturer part.
        """
        from company.models import SupplierPart

        code = self.supplier_part_number
        # Receiving in a purchase order: the supplier of the order
        supplier = getattr(self, '_receive_supplier', None) or self.get_supplier(cache=True)

        if not code or supplier is None:
            return None

        parts = SupplierPart.objects.filter(supplier=supplier)
        by_sku = parts.annotate(sku_compact=_compact('SKU')).filter(sku_compact=code)

        if by_sku.count() == 1:
            return by_sku.first()

        by_mpn = parts.filter(manufacturer_part__in=self._manufacturer_parts())

        if by_mpn.count() == 1:
            return by_mpn.first()

        return None
