from decimal import Decimal
from unittest import mock

from django.contrib.contenttypes.models import ContentType
from django.test import TestCase

from contract.tests.helpers import create_test_contract
from core.forms import User
from insuree.test_helpers import create_test_insuree
from invoice.financial_events import invoice_issued, invoice_paid
from invoice.models import DetailPaymentInvoice, Invoice, PaymentInvoice
from invoice.services import InvoiceService
from invoice.services.paymentInvoice import PaymentInvoiceService
from invoice.tests.helpers import (
    DEFAULT_TEST_DETAIL_PAYMENT_INVOICE_PAYLOAD,
    DEFAULT_TEST_INVOICE_LINE_ITEM_PAYLOAD,
    DEFAULT_TEST_INVOICE_PAYLOAD,
    DEFAULT_TEST_PAYMENT_INVOICE_PAYLOAD,
    create_test_invoice,
    create_test_invoice_line_item,
)
from policy.test_helpers import create_test_policy
from policyholder.tests.helpers import create_test_policy_holder
from product.test_helpers import create_test_product


class _SignalRecorder:
    def __init__(self, test_case, signal):
        self.events = []
        uid = f"test_{id(self)}"
        signal.connect(self._record, weak=False, dispatch_uid=uid)
        test_case.addCleanup(signal.disconnect, dispatch_uid=uid)

    def _record(self, sender, **kwargs):
        self.events.append(kwargs)


class InvoiceFinancialEventsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.filter(username='admin_invoice').first()
        if cls.user is None:
            cls.user = User.objects.create_superuser(username='admin_invoice', password='S\\/pe®Pąßw0rd™')
        cls.contract = create_test_contract(create_test_policy_holder())
        cls.insuree = create_test_insuree(with_family=True)
        product = create_test_product("FinEv01", custom_props={"insurance_period": 12})
        cls.policy = create_test_policy(product=product, insuree=cls.insuree)

    def _convert_result(self, code):
        invoice_data = {
            **DEFAULT_TEST_INVOICE_PAYLOAD,
            'code': code,
            'subject_type': 'contract',
            'subject_id': self.contract.id,
            'thirdparty_type': 'insuree',
            'thirdparty_id': self.insuree.id,
        }
        line = {
            **DEFAULT_TEST_INVOICE_LINE_ITEM_PAYLOAD,
            'line_type': 'policy',
            'line_id': self.policy.id,
        }
        return {'user': self.user, 'invoice_data': invoice_data, 'invoice_data_line': [line, dict(line)]}

    def test_invoice_create_sends_invoice_issued(self):
        recorder = _SignalRecorder(self, invoice_issued)

        result = InvoiceService.invoice_create(result=self._convert_result('FIN_EV_ISSUED'))

        self.assertTrue(result['success'], result)
        invoice = Invoice.objects.get(code='FIN_EV_ISSUED')
        self.assertEqual(len(recorder.events), 1)
        event = recorder.events[0]
        self.assertEqual(event['invoice'].pk, invoice.pk)
        self.assertEqual(event['user'], self.user)
        line_total = Decimal(str(DEFAULT_TEST_INVOICE_LINE_ITEM_PAYLOAD['amount_total']))
        self.assertEqual(event['amount'], 2 * line_total)

    def test_failing_receiver_rolls_back_the_invoice(self):
        failing = mock.Mock(side_effect=RuntimeError("ledger unavailable"))
        invoice_issued.connect(failing, weak=False, dispatch_uid="test_failing_invoice_receiver")
        self.addCleanup(invoice_issued.disconnect, dispatch_uid="test_failing_invoice_receiver")

        with self.assertRaises(RuntimeError):
            InvoiceService.invoice_create(result=self._convert_result('FIN_EV_ROLLBACK'))

        self.assertFalse(Invoice.objects.filter(code='FIN_EV_ROLLBACK').exists())


class PaymentFinancialEventsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.filter(username='admin_invoice').first()
        if cls.user is None:
            cls.user = User.objects.create_superuser(username='admin_invoice', password='S\\/pe®Pąßw0rd™')
        insuree = create_test_insuree(with_family=True)
        product = create_test_product("FinEv02", custom_props={"insurance_period": 12})
        policy = create_test_policy(product=product, insuree=insuree)
        cls.invoice = create_test_invoice(
            create_test_contract(create_test_policy_holder()), insuree, code='FIN_EV_PAID'
        )
        create_test_invoice_line_item(invoice=cls.invoice, line_item=policy, user=cls.user)

    def setUp(self):
        self.service = PaymentInvoiceService(self.user)
        self.recorder = _SignalRecorder(self, invoice_paid)

    def _create_payment(self):
        payment = PaymentInvoice(**DEFAULT_TEST_PAYMENT_INVOICE_PAYLOAD)
        payment.save(user=self.user)
        detail = DetailPaymentInvoice(**{
            **DEFAULT_TEST_DETAIL_PAYMENT_INVOICE_PAYLOAD,
            'subject': self.invoice,
            'subject_type': ContentType.objects.get_for_model(self.invoice),
        })
        detail.payment = payment
        detail.save(user=self.user)
        return payment

    def test_accepted_payment_sends_invoice_paid(self):
        payment = self._create_payment()

        result = self.service.payment_received(payment, DetailPaymentInvoice.DetailPaymentStatus.ACCEPTED)

        self.assertTrue(result['success'], result)
        self.assertEqual(len(self.recorder.events), 1)
        event = self.recorder.events[0]
        self.assertEqual(event['invoice'].pk, self.invoice.pk)
        self.assertEqual(event['payment'].pk, payment.pk)
        self.assertEqual(event['amount'], Decimal(str(DEFAULT_TEST_PAYMENT_INVOICE_PAYLOAD['amount_received'])))
        self.assertEqual(event['date'], DEFAULT_TEST_PAYMENT_INVOICE_PAYLOAD['date_payment'])
        self.assertEqual(event['user'], self.user)

    def test_payment_for_an_already_paid_invoice_sends_nothing(self):
        payment = self._create_payment()
        self.service.payment_received(payment, DetailPaymentInvoice.DetailPaymentStatus.ACCEPTED)
        self.recorder.events.clear()

        self.service.payment_received(payment, DetailPaymentInvoice.DetailPaymentStatus.ACCEPTED)

        self.assertEqual(self.recorder.events, [])

    def test_cancelled_payment_sends_nothing(self):
        payment = self._create_payment()

        self.service.payment_cancelled(payment)

        self.assertEqual(self.recorder.events, [])
