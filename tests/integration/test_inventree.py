"""The plugin on a real InvenTree: lookups, barcode API, purchase order receiving."""

import json
import pathlib

from rest_framework.test import APIClient

SAMPLES = json.loads(
    (pathlib.Path(__file__).resolve().parents[2] / 'docs' / 'samples' / 'barcodes.json').read_text(encoding='utf-8')
)
JUMPER = SAMPLES['IMG20261127082800']['datamatrix']  # 1P60900213421, Q10, 1T298010012537000


def api(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_plugin_is_active(plugin):
    from plugin.mixins import SupplierBarcodeMixin

    assert plugin.is_active() and isinstance(plugin, SupplierBarcodeMixin)


def test_fields_of_the_label(plugin):
    fields = plugin.extract_barcode_fields(JUMPER)
    assert fields == {
        plugin.SUPPLIER_PART_NUMBER: '60900213421',
        plugin.MANUFACTURER_PART_NUMBER: '60900213421',
        plugin.QUANTITY: '10',
        plugin.LOT_CODE: '298010012537000',
        plugin.DATE_CODE: '2025-09-08',
    }


def test_scan_finds_the_supplier_part_with_spaces_in_the_code(plugin, jumper, user):
    _part, mp, sp = jumper
    result = plugin.scan(JUMPER, user)

    assert result is not None
    assert result['supplierpart']['pk'] == sp.pk
    assert result['manufacturerpart']['pk'] == mp.pk


def test_single_part_number_barcode(plugin, jumper, user):
    assert plugin.scan('1P60900213421', user)['supplierpart']['pk'] == jumper[2].pk


def test_manufacturer_part_bought_from_a_distributor(plugin, wurth, user):
    """A Würth part bought from Mouser: the label finds the manufacturer part."""
    from company.models import Company, ManufacturerPart, SupplierPart
    from part.models import Part

    mouser = Company.objects.create(name='IT Mouser', is_supplier=True)
    part = Part.objects.create(name='IT-SPACER', component=True, purchaseable=True)
    mp = ManufacturerPart.objects.create(part=part, manufacturer=wurth, MPN='94518200')
    SupplierPart.objects.create(part=part, supplier=mouser, SKU='710-94518200', manufacturer_part=mp)

    result = plugin.scan(SAMPLES['IMG20261127083011']['datamatrix'], user)

    assert result['manufacturerpart']['pk'] == mp.pk
    assert 'supplierpart' not in result


def test_inactive_companies_are_ignored(plugin):
    """A deactivated Würth company is neither used from the settings nor found by name."""
    from company.models import Company

    previous = {key: plugin.get_setting(key) for key in ('SUPPLIER_ID', 'MANUFACTURER_ID')}

    try:
        old = Company.objects.create(name='Wurth IT old', is_supplier=True, is_manufacturer=True, active=False)
        current = Company.objects.create(name='Würth Elektronik IT current', is_supplier=True, is_manufacturer=True)
        plugin.set_setting('SUPPLIER_ID', old.pk)
        plugin.set_setting('MANUFACTURER_ID', '')

        # Other active Würth companies may exist in the database: then no unique match
        others = Company.objects.filter(active=True, name__iregex=r'w(ü|u|ue)rth').exclude(pk=current.pk)

        if not others.exists():
            assert plugin.get_supplier() == current
            assert plugin.get_manufacturer() == current
        else:
            assert plugin.get_supplier() != old
    finally:
        for key, value in previous.items():
            plugin.set_setting(key, value or '')


def test_unknown_or_foreign_barcodes(plugin, jumper, user):
    assert plugin.scan('[)>\x1e06\x1d1P99999999\x1dQ1\x1e\x04', user) is None
    assert plugin.scan('[)>\x1e06\x1dP296-1-ND\x1d1P60900213421\x1d30P732-1-ND\x1dQ10\x1e\x04', user) is None
    assert plugin.scan('{"part": 1}', user) is None


def test_barcode_api(jumper, user):
    response = api(user).post('/api/barcode/', {'barcode': JUMPER}, format='json')

    assert response.status_code == 200, response.data
    assert response.data['supplierpart']['pk'] == jumper[2].pk
    print('answered by', response.data.get('plugin'))


def test_receive_purchase_order_line(jumper, wurth, user):
    from order.models import PurchaseOrder, PurchaseOrderLineItem
    from stock.models import StockLocation

    part, _mp, sp = jumper
    location = StockLocation.objects.create(name='IT Würth samples')
    order = PurchaseOrder.objects.create(supplier=wurth, reference='PO-IT-WURTH-1', destination=location)
    line = PurchaseOrderLineItem.objects.create(order=order, part=sp, quantity=10)
    order.place_order()

    response = api(user).post(
        '/api/barcode/po-receive/',
        {'barcode': JUMPER, 'purchase_order': order.pk, 'location': location.pk},
        format='json',
    )

    assert response.status_code == 200, response.data
    line.refresh_from_db()
    assert line.received == 10
    item = part.stock_items.get(location=location)
    # The lot of the label is the batch code of the received stock
    assert item.quantity == 10 and item.batch == '298010012537000'


def test_receive_uses_the_supplier_of_the_order(plugin, user):
    """Scanned inside an order of another Würth company than the one of the settings (or a deleted one)."""
    from company.models import Company, SupplierPart
    from order.models import PurchaseOrder, PurchaseOrderLineItem
    from part.models import Part
    from stock.models import StockLocation

    other = Company.objects.create(name='IT Wurth duplicate', is_supplier=True)
    previous = plugin.get_setting('SUPPLIER_ID')
    plugin.set_setting('SUPPLIER_ID', 999999)  # a company which does not exist any more

    try:
        part = Part.objects.create(name='IT-SPACER-PO', component=True, purchaseable=True)
        sp = SupplierPart.objects.create(part=part, supplier=other, SKU='94518200')
        location = StockLocation.objects.create(name='IT receive')
        order = PurchaseOrder.objects.create(supplier=other, reference='PO-IT-WURTH-2', destination=location)
        line = PurchaseOrderLineItem.objects.create(order=order, part=sp, quantity=20)
        order.place_order()

        response = api(user).post(
            '/api/barcode/po-receive/',
            {'barcode': SAMPLES['IMG20261127083011']['datamatrix'], 'purchase_order': order.pk},
            format='json',
        )

        assert response.status_code == 200, response.data
        line.refresh_from_db()
        assert line.received == 20
    finally:
        plugin.set_setting('SUPPLIER_ID', previous or '')
