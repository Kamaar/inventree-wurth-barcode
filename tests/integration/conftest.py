"""Integration tests on a real InvenTree (the CI uses the inventree/inventree:stable image).

Environment:
    INVENTREE_SRC                    path of src/backend/InvenTree
    INVENTREE_DB_ENGINE / _DB_NAME   a migrated database (sqlite is enough)
    INVENTREE_PLUGINS_ENABLED=True, INVENTREE_PLUGIN_TESTING=True, INVENTREE_PLUGIN_TESTING_SETUP=True

Every test runs in a transaction which is rolled back: the database is left as it was.
"""

import os
import sys

import pytest

sys.path.insert(0, os.environ['INVENTREE_SRC'])
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'InvenTree.settings')

from InvenTree.wsgi import application  # noqa: F401 - loads Django and the plugin registry


@pytest.fixture(autouse=True)
def rollback():
    from django.db import transaction

    with transaction.atomic():
        yield
        transaction.set_rollback(True)


@pytest.fixture
def plugin():
    from plugin.registry import registry

    p = registry.get_plugin('wurth-barcode')
    assert p is not None, 'The WurthBarcodePlugin is not loaded'
    return p


@pytest.fixture
def wurth(plugin):
    """Würth Elektronik as supplier and manufacturer, selected in the plugin settings."""
    from company.models import Company

    company = Company.objects.create(name='Würth Elektronik IT', is_supplier=True, is_manufacturer=True)
    previous = {key: plugin.get_setting(key) for key in ('SUPPLIER_ID', 'MANUFACTURER_ID')}
    plugin.set_setting('SUPPLIER_ID', company.pk)
    plugin.set_setting('MANUFACTURER_ID', company.pk)

    yield company

    # The settings are cached outside the database transaction
    for key, value in previous.items():
        plugin.set_setting(key, value or '')


@pytest.fixture
def user():
    from django.contrib.auth.models import User

    return User.objects.create_superuser('it-wurth', 'it-wurth@example.com', 'it-wurth-password')


@pytest.fixture
def jumper(wurth):
    """Part 609 002 134 21 (WR-PHD jumper) with its manufacturer and supplier parts, codes with spaces."""
    from company.models import ManufacturerPart, SupplierPart
    from part.models import Part

    part = Part.objects.create(name='IT-WR-PHD-JUMPER', component=True, purchaseable=True, active=True)
    mp = ManufacturerPart.objects.create(part=part, manufacturer=wurth, MPN='609 002 134 21')
    sp = SupplierPart.objects.create(part=part, supplier=wurth, SKU='609 002 134 21', manufacturer_part=mp)
    return part, mp, sp
