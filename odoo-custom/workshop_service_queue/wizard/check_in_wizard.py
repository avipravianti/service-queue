# -*- coding: utf-8 -*-
import pytz
from odoo import api, fields, models, _
from ..models.workshop_idms import compact_license_plate


class WorkshopCheckInWizard(models.TransientModel):
    _name = "workshop.check.in.wizard"
    _description = "Wizard Check-In Kendaraan (Security)"

    branch_id = fields.Many2one(
        "workshop.branch",
        string="Cabang",
        required=True,
        default=lambda self: self.env["workshop.branch"].get_default_branch(),
    )
    license_plate = fields.Char(
        string="Nomor Polisi",
        required=True,
        help="Masukkan nomor polisi kendaraan (mis. B 1234 TUN) untuk melihat info reservasi booking IDMS.",
    )

    # Preview Info Reservasi Booking / IDMS (read-only)
    preview_status = fields.Selection(
        [
            ("empty", "Belum Diisi"),
            ("duplicate", "Sudah Check-In Hari Ini"),
            ("booking", "Booking Terdaftar"),
            ("non_booking_known", "Non-Booking (Terdaftar di IDMS)"),
            ("new_customer", "Non-Booking (Customer Baru)"),
            ("idms_down", "IDMS Sedang Gangguan (E7)"),
        ],
        string="Status Pengecekan",
        compute="_compute_booking_preview",
    )
    preview_message = fields.Char(
        string="Info Pengecekan",
        compute="_compute_booking_preview",
    )
    reservation_no = fields.Char(
        string="No. Reservasi IDMS",
        compute="_compute_booking_preview",
    )
    scheduled_arrival = fields.Datetime(
        string="Jadwal Kedatangan (Booking)",
        compute="_compute_booking_preview",
    )
    customer_name = fields.Char(
        string="Nama Customer",
        compute="_compute_booking_preview",
    )
    customer_phone = fields.Char(
        string="No. Telepon",
        compute="_compute_booking_preview",
    )
    customer_type = fields.Selection(
        [("retail", "Retail"), ("fleet", "Fleet")],
        string="Tipe Customer",
        compute="_compute_booking_preview",
    )
    vehicle_info = fields.Char(
        string="Kendaraan",
        compute="_compute_booking_preview",
    )
    service_notes = fields.Text(
        string="Keluhan / Catatan Service",
        compute="_compute_booking_preview",
    )
    last_pkb_number = fields.Char(
        string="No. PKB Terakhir",
        compute="_compute_booking_preview",
    )
    last_pkb_date = fields.Date(
        string="Tanggal PKB Terakhir",
        compute="_compute_booking_preview",
    )
    confirmed_reservation_ids = fields.Many2many(
        "workshop.idms.reservation",
        string="Daftar Reservasi Booking Aktif",
        compute="_compute_confirmed_reservations",
    )

    @api.depends("branch_id")
    def _compute_confirmed_reservations(self):
        Reservation = self.env["workshop.idms.reservation"].sudo()
        for rec in self:
            if rec.branch_id:
                rec.confirmed_reservation_ids = Reservation.search(
                    [("branch_id", "=", rec.branch_id.id), ("state", "=", "confirmed")],
                    order="scheduled_arrival asc",
                    limit=15,
                )
            else:
                rec.confirmed_reservation_ids = False

    @api.depends("branch_id", "license_plate")
    def _compute_booking_preview(self):
        Ticket = self.env["workshop.queue.ticket"].sudo()
        Reservation = self.env["workshop.idms.reservation"].sudo()
        Vehicle = self.env["workshop.idms.vehicle"].sudo()

        for rec in self:
            rec.preview_status = "empty"
            rec.preview_message = False
            rec.reservation_no = False
            rec.scheduled_arrival = False
            rec.customer_name = False
            rec.customer_phone = False
            rec.customer_type = False
            rec.vehicle_info = False
            rec.service_notes = False
            rec.last_pkb_number = False
            rec.last_pkb_date = False

            plate_comp = compact_license_plate(rec.license_plate)
            if not rec.branch_id or len(plate_comp) < 3:
                continue

            branch = rec.branch_id
            today = branch.get_branch_today()

            # Cek duplikat check-in hari ini (E3)
            existing = Ticket.search(
                [
                    ("branch_id", "=", branch.id),
                    ("queue_date", "=", today),
                    ("plate_compact", "=", plate_comp),
                    ("state", "not in", ["cancelled", "gate_out"]),
                ],
                limit=1,
            )
            if existing:
                rec.preview_status = "duplicate"
                rec.preview_message = _(
                    "Kendaraan %s sudah check-in hari ini dengan nomor antrian %s."
                ) % (existing.license_plate, existing.name)
                rec.customer_name = existing.customer_name
                rec.customer_type = existing.customer_type
                rec.reservation_no = existing.reservation_no
                continue

            if branch.idms_simulate_down:
                rec.preview_status = "idms_down"
                rec.preview_message = _(
                    "Simulasi IDMS Down aktif — antrian akan dibuat lokal sebagai Non-Booking (Belum Terverifikasi)."
                )
                continue

            # Cek Reservasi IDMS sesuai toleransi hari (E2) & jam terdekat (E11)
            now_utc = fields.Datetime.now()
            tz = pytz.timezone(branch.timezone or "Asia/Jakarta")
            now_local = pytz.UTC.localize(now_utc).astimezone(tz)
            tolerance = branch.booking_tolerance_days

            candidates = Reservation.search(
                [
                    ("branch_id", "=", branch.id),
                    ("plate_compact", "=", plate_comp),
                    ("state", "=", "confirmed"),
                ]
            )
            eligible = []
            for res in candidates:
                arr_local = pytz.UTC.localize(res.scheduled_arrival).astimezone(tz)
                day_diff = abs((arr_local.date() - now_local.date()).days)
                if tolerance == 0 or day_diff <= tolerance:
                    delta_sec = abs((res.scheduled_arrival - now_utc).total_seconds())
                    eligible.append((delta_sec, res))

            if eligible:
                eligible.sort(key=lambda item: item[0])
                res = eligible[0][1]
                rec.preview_status = "booking"
                rec.preview_message = _(
                    "Reservasi Booking ditemukan! Akan mendapat nomor antrian BOOKING (B-xxx)."
                )
                rec.reservation_no = res.name
                rec.scheduled_arrival = res.scheduled_arrival
                rec.customer_name = res.customer_name
                rec.customer_phone = res.customer_phone
                rec.customer_type = res.customer_type
                rec.vehicle_info = " ".join(
                    filter(None, [res.vehicle_brand, res.vehicle_model, res.vehicle_year, res.vehicle_color])
                )
                rec.service_notes = res.service_notes
                continue

            # Jika tidak booking -> cek Vehicle Info / PKB terakhir
            veh = Vehicle.search(
                [("branch_id", "=", branch.id), ("plate_compact", "=", plate_comp)],
                order="last_pkb_date desc, id desc",
                limit=1,
            )
            if veh:
                rec.preview_status = "non_booking_known"
                rec.preview_message = _(
                    "Tidak ada reservasi booking aktif. Data kendaraan ditemukan di IDMS -> Antrian NON-BOOKING (N-xxx)."
                )
                rec.customer_name = veh.customer_name
                rec.customer_phone = veh.customer_phone
                rec.customer_type = veh.customer_type
                rec.vehicle_info = " ".join(
                    filter(None, [veh.vehicle_brand, veh.vehicle_model, veh.vehicle_year, veh.vehicle_color])
                )
                rec.last_pkb_number = veh.last_pkb_number
                rec.last_pkb_date = veh.last_pkb_date
            else:
                rec.preview_status = "new_customer"
                rec.preview_message = _(
                    "Nomor polisi belum terdaftar di IDMS -> Antrian NON-BOOKING (N-xxx) dengan status Customer Baru."
                )

    def action_check_in(self):
        self.ensure_one()
        ticket = self.env["workshop.queue.ticket"].create_check_in(
            branch_id=self.branch_id.id,
            license_plate=self.license_plate,
        )
        return {
            "name": _("Tiket Antrian %s") % ticket.name,
            "type": "ir.actions.act_window",
            "res_model": "workshop.queue.ticket",
            "res_id": ticket.id,
            "view_mode": "form",
            "target": "current",
        }
