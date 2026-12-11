# -*- coding: utf-8 -*-
from datetime import timedelta
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestWorkshopServiceQueue(TransactionCase):
    def setUp(self):
        super().setUp()
        self.branch = self.env["workshop.branch"].create(
            {
                "name": "Cabang Test Bengkel",
                "code": "TST-01",
                "timezone": "Asia/Jakarta",
                "closing_hour": 17.0,
                "booking_tolerance_days": 1,
                "idms_mode": "mock",
            }
        )
        self.user_sa1 = self.env["res.users"].create(
            {
                "name": "SA Reguler Test",
                "login": "sa1_test@example.com",
                "groups_id": [(6, 0, [self.env.ref("workshop_service_queue.group_workshop_sa").id])],
            }
        )
        self.user_sa2 = self.env["res.users"].create(
            {
                "name": "SA Khusus Booking Test",
                "login": "sa2_booking_test@example.com",
                "groups_id": [(6, 0, [self.env.ref("workshop_service_queue.group_workshop_sa").id])],
            }
        )
        self.sa_regular = self.env["workshop.sa"].create(
            {
                "name": "SA Reguler",
                "code": "SA-REG",
                "branch_id": self.branch.id,
                "user_id": self.user_sa1.id,
                "counter_number": 1,
                "counter_name": "Meja 1",
                "is_booking_only": False,
            }
        )
        self.sa_booking_only = self.env["workshop.sa"].create(
            {
                "name": "SA Booking Only",
                "code": "SA-BKG",
                "branch_id": self.branch.id,
                "user_id": self.user_sa2.id,
                "counter_number": 2,
                "counter_name": "Meja 2",
                "is_booking_only": True,
            }
        )
        self.Ticket = self.env["workshop.queue.ticket"]

    def test_01_booking_and_non_booking_flow_with_gate_out_retail_vs_fleet(self):
        """Test full lifecycle: Check In -> Call Next (Booking first) -> Start -> Finish -> Counter Call -> Paid QR -> Gate Out."""
        now = fields.Datetime.now()
        self.env["workshop.idms.reservation"].create(
            {
                "name": "RSV-TEST-01",
                "branch_id": self.branch.id,
                "license_plate": "B 1001 AAA",
                "scheduled_arrival": now,
                "customer_name": "Budi Retail",
                "customer_type": "retail",
                "vehicle_brand": "Toyota",
                "vehicle_model": "Avanza",
            }
        )
        self.env["workshop.idms.vehicle"].create(
            {
                "branch_id": self.branch.id,
                "license_plate": "B 2002 FLT",
                "customer_name": "PT Armada Fleet",
                "customer_type": "fleet",
                "vehicle_brand": "Daihatsu",
                "vehicle_model": "Gran Max",
                "pkb_payment_status": "unpaid",
            }
        )

        # Check-in Non-Booking Fleet first, then Booking Retail
        t_non = self.Ticket.create_check_in(self.branch.id, "b 2002 flt")
        t_bkg = self.Ticket.create_check_in(self.branch.id, "B 1001 AAA")

        self.assertEqual(t_non.name, "N-001")
        self.assertEqual(t_non.queue_type, "non_booking")
        self.assertEqual(t_non.customer_type, "fleet")
        self.assertEqual(t_bkg.name, "B-001")
        self.assertEqual(t_bkg.queue_type, "booking")

        # Call Next must prioritize Booking (B-001) even though N-001 checked in earlier
        called = self.Ticket.with_user(self.user_sa1).action_call_next(branch_id=self.branch.id)
        self.assertEqual(called, t_bkg)
        self.assertEqual(t_bkg.sa_id, self.sa_regular)
        self.assertEqual(t_bkg.state, "called")

        # SA Khusus Booking cannot call Non-Booking (Catatan #1)
        with self.assertRaises(UserError):
            t_non.with_user(self.user_sa2).action_call_ticket()

        # Complete Retail ticket lifecycle
        t_bkg.with_user(self.user_sa1).action_start_service()
        self.assertEqual(t_bkg.state, "in_progress")
        t_bkg.with_user(self.user_sa1).action_finish_service()
        self.assertEqual(t_bkg.state, "finish")
        t_bkg.with_user(self.user_sa1).action_counter_call()
        self.assertTrue(t_bkg.counter_called)

        # Retail unpaid MUST be rejected at Gate Out
        with self.assertRaises(UserError):
            self.Ticket.action_gate_out(branch_id=self.branch.id, license_plate="B 1001 AAA")

        # Mark Paid -> QR Gate Pass generated -> Gate Out via QR succeeds
        t_bkg.action_mark_paid()
        self.assertTrue(t_bkg.gate_pass_token)
        out_retail = self.Ticket.action_gate_out(branch_id=self.branch.id, qr_token=t_bkg.gate_pass_token)
        self.assertEqual(out_retail.state, "gate_out")

        # Fleet ticket can Gate Out WITHOUT being paid
        t_non.with_user(self.user_sa1).action_call_ticket()
        t_non.with_user(self.user_sa1).action_start_service()
        t_non.with_user(self.user_sa1).action_finish_service()
        out_fleet = self.Ticket.action_gate_out(branch_id=self.branch.id, license_plate="B 2002 FLT")
        self.assertEqual(out_fleet.state, "gate_out")
        self.assertEqual(out_fleet.payment_status, "unpaid")

    def test_02_edge_cases_e1_e2_e3_e4_e8_e11(self):
        """Test E1 (New Customer), E2 (Tolerance), E3 (Duplicate), E4 (Edit Plate), E8 (Transfer), E11 (Duplicate Booking)."""
        now = fields.Datetime.now()

        # E1: Customer Baru (tidak ada di Reservation maupun Vehicle)
        t_new = self.Ticket.create_check_in(self.branch.id, "D 9191 NEW")
        self.assertEqual(t_new.queue_type, "non_booking")
        self.assertTrue(t_new.is_new_customer)

        # E3: Duplicate check-in same day rejected
        with self.assertRaises(UserError):
            self.Ticket.create_check_in(self.branch.id, "D9191NEW")

        # E4: Edit plate before called -> allowed + audit log created
        t_new.action_update_plate("D 9192 FIX", reason="Salah ketik")
        self.assertEqual(t_new.license_plate, "D 9192 FIX")
        self.assertTrue(t_new.audit_log_ids.filtered(lambda a: a.action_type == "edit_plate"))

        # E11: Duplicate booking same plate -> picks closest scheduled_arrival
        r_far = self.env["workshop.idms.reservation"].create(
            {
                "name": "RSV-FAR",
                "branch_id": self.branch.id,
                "license_plate": "B 5555 DUP",
                "scheduled_arrival": now + timedelta(hours=5),
                "customer_name": "Pelanggan Ganda",
            }
        )
        r_near = self.env["workshop.idms.reservation"].create(
            {
                "name": "RSV-NEAR",
                "branch_id": self.branch.id,
                "license_plate": "B 5555 DUP",
                "scheduled_arrival": now + timedelta(minutes=15),
                "customer_name": "Pelanggan Ganda",
            }
        )
        t_dup = self.Ticket.create_check_in(self.branch.id, "B 5555 DUP", check_in_dt=now)
        self.assertEqual(t_dup.reservation_no, r_near.name)

        # E4: After called, edit plate MUST fail
        t_dup.with_user(self.user_sa1).action_call_ticket()
        with self.assertRaises(UserError):
            t_dup.action_update_plate("B 5556 XXX")

        # E8: Transfer SA -> updates SA, counter, and audit log
        t_dup.action_transfer_sa(self.sa_booking_only.id, reason="SA1 istirahat")
        self.assertEqual(t_dup.sa_id, self.sa_booking_only)
        self.assertEqual(t_dup.counter_name, "Meja 2")
        self.assertTrue(t_dup.audit_log_ids.filtered(lambda a: a.action_type == "transfer_sa"))

        # E2: Booking tolerance (branch tolerance=1 day -> +3 days should be Non-Booking; tolerance=0 -> Booking)
        self.env["workshop.idms.reservation"].create(
            {
                "name": "RSV-PLUS3",
                "branch_id": self.branch.id,
                "license_plate": "B 3333 TOL",
                "scheduled_arrival": now + timedelta(days=3),
                "customer_name": "Early Bird",
            }
        )
        t_out_tol = self.Ticket.create_check_in(self.branch.id, "B 3333 TOL", check_in_dt=now)
        self.assertEqual(t_out_tol.queue_type, "non_booking")

        # Change tolerance to 0 (tanpa batas) -> another +3 days reservation becomes Booking
        self.branch.booking_tolerance_days = 0
        self.env["workshop.idms.reservation"].create(
            {
                "name": "RSV-UNLIM",
                "branch_id": self.branch.id,
                "license_plate": "B 4444 TOL",
                "scheduled_arrival": now + timedelta(days=10),
                "customer_name": "Unlimited Tolerance",
            }
        )
        t_in_tol = self.Ticket.create_check_in(self.branch.id, "B 4444 TOL", check_in_dt=now)
        self.assertEqual(t_in_tol.queue_type, "booking")

    def test_03_edge_cases_e5_e7_e9(self):
        """Test E5 (Absent -> Auto No Show), E7 (IDMS Down -> Unverified -> Retry Sync), E9 (Daily Reset)."""
        # E7: Simulate IDMS down
        self.branch.idms_simulate_down = True
        t_down = self.Ticket.create_check_in(self.branch.id, "B 7070 ERR")
        self.assertEqual(t_down.queue_type, "non_booking")
        self.assertEqual(t_down.idms_sync_status, "unverified")

        # Bring IDMS back online -> cron retry sync succeeds
        self.branch.idms_simulate_down = False
        synced = self.Ticket.cron_retry_idms_sync()
        self.assertGreaterEqual(synced, 1)
        self.assertEqual(t_down.idms_sync_status, "synced")

        # E5: Absent -> Auto No Show after closing hour
        t_down.with_user(self.user_sa1).action_call_ticket()
        t_down.action_mark_absent()
        self.assertEqual(t_down.state, "absent")
        # Force closing hour to 0.0 so cron treats current time as past closing
        self.branch.closing_hour = 0.0
        self.Ticket.cron_auto_no_show()
        self.assertEqual(t_down.state, "no_show")

        # E9: Daily reset closes yesterday's waiting tickets as cancelled
        yesterday = self.branch.get_branch_today() - timedelta(days=1)
        t_old = self.Ticket.create(
            {
                "name": "N-099",
                "branch_id": self.branch.id,
                "queue_date": yesterday,
                "sequence_number": 99,
                "queue_type": "non_booking",
                "state": "check_in",
                "license_plate": "B 9090 OLD",
            }
        )
        self.Ticket.cron_daily_reset()
        self.assertEqual(t_old.state, "cancelled")
