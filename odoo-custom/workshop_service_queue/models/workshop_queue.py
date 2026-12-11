# -*- coding: utf-8 -*-
import base64
import logging
import uuid
import psycopg2
from markupsafe import Markup
from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import html_sanitize
from .workshop_idms import (
    WorkshopIdmsError,
    compact_license_plate,
    normalize_license_plate,
)

_logger = logging.getLogger(__name__)


class WorkshopQueueTicket(models.Model):
    _name = "workshop.queue.ticket"
    _description = "Tiket Antrian Service Bengkel"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "queue_date desc, priority_rank asc, sequence_number asc, id asc"

    name = fields.Char(
        string="Nomor Antrian",
        required=True,
        readonly=True,
        copy=False,
        index=True,
        tracking=True,
    )
    branch_id = fields.Many2one(
        "workshop.branch",
        string="Cabang",
        required=True,
        default=lambda self: self.env["workshop.branch"].get_default_branch(),
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    queue_date = fields.Date(
        string="Tanggal Antrian",
        required=True,
        default=lambda self: self._default_queue_date(),
        index=True,
        readonly=True,
    )
    sequence_number = fields.Integer(
        string="Nomor Urut Harian",
        required=True,
        readonly=True,
        default=1,
    )
    queue_type = fields.Selection(
        [
            ("booking", "Booking"),
            ("non_booking", "Non-Booking"),
        ],
        string="Tipe Antrian",
        required=True,
        default="non_booking",
        index=True,
        tracking=True,
    )
    priority_rank = fields.Integer(
        string="Prioritas",
        compute="_compute_priority_rank",
        store=True,
        index=True,
        help="1 = Booking (tampil paling atas & diprioritaskan), 2 = Non-Booking.",
    )

    # Status Siklus Antrian
    state = fields.Selection(
        [
            ("check_in", "Check In (Menunggu)"),
            ("called", "Dipanggil"),
            ("absent", "Tidak Hadir"),
            ("in_progress", "On Progress (Dilayani)"),
            ("finish", "Finish (Selesai)"),
            ("gate_out", "Gate Out"),
            ("no_show", "No Show"),
            ("cancelled", "Batal / Tidak Terlayani"),
        ],
        string="Status Antrian",
        default="check_in",
        required=True,
        index=True,
        tracking=True,
    )

    # Data Kendaraan & Customer (disimpan di backend saja — Catatan Tambahan #8)
    license_plate = fields.Char(
        string="Nomor Polisi",
        required=True,
        index=True,
        tracking=True,
    )
    plate_compact = fields.Char(
        string="Nopol Compact",
        compute="_compute_plate_compact",
        store=True,
        index=True,
    )
    is_new_customer = fields.Boolean(
        string="Customer Baru (New Customer)",
        default=False,
        tracking=True,
        help="Aktif jika nomor polisi belum terdaftar di IDMS (Reservation maupun Vehicle Info/WO). Dilengkapi SA saat penerimaan (E1).",
    )
    customer_type = fields.Selection(
        [
            ("retail", "Retail"),
            ("fleet", "Fleet"),
        ],
        string="Tipe Customer",
        default="retail",
        required=True,
        tracking=True,
        help="Retail wajib lunas + scan QR Gate Pass saat Gate Out; Fleet boleh keluar tanpa lunas.",
    )
    customer_name = fields.Char(string="Nama Customer", tracking=True)
    customer_phone = fields.Char(string="No. Telepon Customer")
    vehicle_brand = fields.Char(string="Merk Kendaraan")
    vehicle_model = fields.Char(string="Model / Tipe Kendaraan")
    vehicle_year = fields.Char(string="Tahun Kendaraan")
    vehicle_color = fields.Char(string="Warna Kendaraan")
    service_notes = fields.Text(string="Keluhan / Catatan Service")

    # Data IDMS (Backend Only)
    reservation_no = fields.Char(string="No. Reservasi IDMS", readonly=True)
    scheduled_arrival = fields.Datetime(string="Scheduled Arrival IDMS", readonly=True)
    last_pkb_number = fields.Char(string="No. PKB Terakhir (IDMS)", readonly=True)
    last_pkb_date = fields.Date(string="Tanggal PKB Terakhir (IDMS)", readonly=True)
    current_pkb_number = fields.Char(
        string="No. PKB Service Hari Ini",
        tracking=True,
        help="Diisi saat penerimaan SA (pembuatan PKB di IDMS).",
    )
    idms_sync_status = fields.Selection(
        [
            ("synced", "Tersinkronisasi IDMS"),
            ("unverified", "Belum Terverifikasi (IDMS Down)"),
            ("sync_pending", "Menunggu Sinkron Ulang"),
        ],
        string="Status Sinkron IDMS",
        default="synced",
        tracking=True,
    )
    idms_last_error = fields.Text(string="Error Terakhir IDMS", readonly=True)

    # Assignment Service Advisor
    sa_id = fields.Many2one(
        "workshop.sa",
        string="Service Advisor (SA)",
        ondelete="set null",
        index=True,
        tracking=True,
    )
    sa_user_id = fields.Many2one(
        "res.users",
        string="User SA",
        related="sa_id.user_id",
        store=True,
        readonly=True,
    )
    counter_name = fields.Char(
        string="Meja / Counter SA",
        tracking=True,
    )
    checked_in_by = fields.Many2one(
        "res.users",
        string="Check-In Oleh (Security)",
        default=lambda self: self.env.user,
        readonly=True,
    )
    checked_out_by = fields.Many2one(
        "res.users",
        string="Gate Out Oleh (Security)",
        readonly=True,
    )

    # Timestamp & KPI (Stored untuk Laporan Pivot / Graph)
    check_in_time = fields.Datetime(
        string="Waktu Check In",
        default=fields.Datetime.now,
        required=True,
        readonly=True,
    )
    first_called_time = fields.Datetime(string="Waktu Pertama Dipanggil", readonly=True)
    last_called_time = fields.Datetime(string="Waktu Panggilan Terakhir", readonly=True)
    service_start_time = fields.Datetime(string="Waktu Mulai Layani", readonly=True)
    service_end_time = fields.Datetime(string="Waktu Selesai (Finish)", readonly=True)
    counter_call_time = fields.Datetime(string="Waktu Counter Call (Kasir)", readonly=True)
    payment_paid_time = fields.Datetime(string="Waktu Lunas Pembayaran", readonly=True)
    gate_out_time = fields.Datetime(string="Waktu Gate Out", readonly=True)

    call_wait_minutes = fields.Float(
        string="Waktu Tunggu Panggil (Menit)",
        compute="_compute_kpi_durations",
        store=True,
        digits=(10, 2),
        help="Selisih waktu dari Check In sampai pertama kali dipanggil SA.",
    )
    waiting_minutes = fields.Float(
        string="Waktu Tunggu Layanan (Menit)",
        compute="_compute_kpi_durations",
        store=True,
        digits=(10, 2),
        help="Selisih waktu dari Check In sampai mulai dilayani SA (atau dipanggil pertama jika belum mulai).",
    )
    service_minutes = fields.Float(
        string="Waktu Layanan SA / Bengkel (Menit)",
        compute="_compute_kpi_durations",
        store=True,
        digits=(10, 2),
        help="Selisih waktu dari Mulai Layani sampai Selesai (Finish).",
    )
    total_duration_minutes = fields.Float(
        string="Total Durasi di Bengkel (Menit)",
        compute="_compute_kpi_durations",
        store=True,
        digits=(10, 2),
        help="Selisih waktu dari Check In sampai Gate Out (atau Finish).",
    )

    # Counter Panggilan, Pembayaran & Gate Pass QR
    recall_count = fields.Integer(string="Jumlah Panggil Ulang", default=0, readonly=True)
    absent_count = fields.Integer(string="Jumlah Tidak Hadir", default=0, readonly=True)
    counter_called = fields.Boolean(string="Sudah Dipanggil ke Kasir", default=False, tracking=True)
    payment_status = fields.Selection(
        [
            ("unpaid", "Belum Lunas"),
            ("paid", "Lunas"),
        ],
        string="Status Pembayaran",
        default="unpaid",
        required=True,
        tracking=True,
    )
    gate_pass_token = fields.Char(
        string="Token QR Gate Pass",
        readonly=True,
        copy=False,
        index=True,
    )
    gate_pass_qr_image = fields.Binary(
        string="QR Gate Pass",
        compute="_compute_gate_pass_qr_image",
    )
    cancel_reason = fields.Char(string="Alasan Batal / Tutup", readonly=True)
    is_admin_monitor = fields.Boolean(
        string="Mode Monitoring Admin",
        compute="_compute_is_admin_monitor",
    )

    # Relasi Logs
    audit_log_ids = fields.One2many(
        "workshop.queue.audit.log", "ticket_id", string="Audit Log Perubahan"
    )
    idms_log_ids = fields.One2many(
        "workshop.idms.queue.log", "ticket_id", string="Log Integrasi IDMS"
    )

    _sql_constraints = [
        (
            "branch_date_name_uniq",
            "unique(branch_id, queue_date, name)",
            "Nomor antrian duplikat pada cabang dan tanggal yang sama!",
        ),
    ]

    def _default_queue_date(self):
        branch = self.env["workshop.branch"].get_default_branch()
        if branch:
            return branch.get_branch_today()
        return fields.Date.context_today(self)

    def _compute_is_admin_monitor(self):
        is_admin = self.env.user.has_group("workshop_service_queue.group_workshop_admin")
        for rec in self:
            rec.is_admin_monitor = is_admin

    def _ensure_not_admin_monitor(self):
        if self.env.user.has_group("workshop_service_queue.group_workshop_admin"):
            raise UserError(
                _("Mode Monitoring Admin hanya dapat melihat aktivitas SA (tidak dapat memproses panggilan SA).")
            )

    @api.depends("queue_type")
    def _compute_priority_rank(self):
        for rec in self:
            rec.priority_rank = 1 if rec.queue_type == "booking" else 2

    @api.depends("license_plate")
    def _compute_plate_compact(self):
        for rec in self:
            rec.plate_compact = compact_license_plate(rec.license_plate)

    @api.depends(
        "check_in_time",
        "first_called_time",
        "service_start_time",
        "service_end_time",
        "gate_out_time",
    )
    def _compute_kpi_durations(self):
        for rec in self:
            call_wait = 0.0
            wait_min = 0.0
            svc_min = 0.0
            total_min = 0.0
            if rec.check_in_time and rec.first_called_time:
                call_wait = max(0.0, (rec.first_called_time - rec.check_in_time).total_seconds() / 60.0)
            if rec.check_in_time and rec.service_start_time:
                wait_min = max(0.0, (rec.service_start_time - rec.check_in_time).total_seconds() / 60.0)
            elif call_wait > 0:
                wait_min = call_wait
            if rec.service_start_time and rec.service_end_time:
                svc_min = max(0.0, (rec.service_end_time - rec.service_start_time).total_seconds() / 60.0)
            end_ref = rec.gate_out_time or rec.service_end_time
            if rec.check_in_time and end_ref:
                total_min = max(0.0, (end_ref - rec.check_in_time).total_seconds() / 60.0)
            rec.call_wait_minutes = round(call_wait, 2)
            rec.waiting_minutes = round(wait_min, 2)
            rec.service_minutes = round(svc_min, 2)
            rec.total_duration_minutes = round(total_min, 2)

    @api.depends("gate_pass_token")
    def _compute_gate_pass_qr_image(self):
        Report = self.env["ir.actions.report"]
        for rec in self:
            if rec.gate_pass_token:
                try:
                    png_bytes = Report.barcode(
                        "QR",
                        rec.gate_pass_token,
                        width=240,
                        height=240,
                    )
                    rec.gate_pass_qr_image = base64.b64encode(png_bytes)
                except Exception as exc:
                    _logger.warning("Failed generating QR barcode for ticket %s: %s", rec.name, exc)
                    rec.gate_pass_qr_image = False
            else:
                rec.gate_pass_qr_image = False

    def _next_daily_sequence(self, branch, queue_date, queue_type):
        """
        Thread-safe / concurrency-safe daily queue sequence generator.
        Booking: B-001, B-002 ... | Non-Booking: N-001, N-002 ...
        Resets automatically each new queue_date starting from 1.
        """
        self.env.cr.execute(
            "SELECT id FROM workshop_branch WHERE id = %s FOR UPDATE",
            (branch.id,),
        )
        self.env.cr.execute(
            """
            SELECT COALESCE(MAX(sequence_number), 0)
            FROM workshop_queue_ticket
            WHERE branch_id = %s AND queue_date = %s AND queue_type = %s
            """,
            (branch.id, queue_date, queue_type),
        )
        max_seq = self.env.cr.fetchone()[0] or 0
        next_seq = max_seq + 1
        prefix = "B" if queue_type == "booking" else "N"
        return next_seq, "%s-%03d" % (prefix, next_seq)

    def _wsq_log(self, body="", **kwargs):
        """Catat log aktivitas di chatter sebagai note internal.
        Memakai _message_log (bukan message_post) agar tidak gagal ketika user
        yang login (mis. Security / SA) belum memiliki alamat email pengirim.
        """
        safe_body = Markup(html_sanitize(body or ""))
        for rec in self:
            try:
                rec.sudo()._message_log(body=safe_body)
            except Exception as exc:
                _logger.warning("Gagal mencatat chatter untuk %s: %s", rec.display_name, exc)
        return True

    def _log_audit(self, action_type, old_value=False, new_value=False, reason=False):
        self.ensure_one()
        self.env["workshop.queue.audit.log"].sudo().create(
            {
                "ticket_id": self.id,
                "branch_id": self.branch_id.id,
                "action_type": action_type,
                "old_value": old_value or "",
                "new_value": new_value or "",
                "reason": reason or "",
                "user_id": self.env.uid,
            }
        )

    def _sync_idms_service_queue(self, event_type):
        self.ensure_one()
        connector = self.env["workshop.idms.connector"]
        ok, err = connector.push_service_queue(self, event_type=event_type)
        if ok:
            if self.idms_sync_status == "sync_pending":
                self.write({"idms_sync_status": "synced", "idms_last_error": False})
        else:
            vals = {"idms_last_error": err}
            if self.idms_sync_status != "unverified":
                vals["idms_sync_status"] = "sync_pending"
            self.write(vals)
        return ok

    # -------------------------------------------------------------------------
    # STEP 2-6: CHECK IN SECURITY
    # -------------------------------------------------------------------------
    @api.model
    def create_check_in(self, branch_id, license_plate, check_in_dt=None):
        """
        Main Check-In workflow (Security Mobile / Backend Wizard):
        - Normalisasi & validasi nomor polisi
        - E3: Tolak duplikat check-in di hari yang sama & tampilkan nomor antrian yang sudah ada
        - Inquiry IDMS Reservation (E2 toleransi 0-7 hari, E11 booking ganda jam terdekat)
        - Jika tidak booking -> Inquiry IDMS Vehicle Info / WO (PKB terakhir)
        - E1: Jika tidak ada di IDMS -> Non-Booking & tandai Customer Baru
        - E7: Jika IDMS down/timeout -> Tetap buat Non-Booking lokal status 'unverified', sinkron ulang otomatis
        - Generate nomor harian B-001 / N-001 & kirim ke IDMS Service Queue
        """
        plate_norm = normalize_license_plate(license_plate)
        plate_comp = compact_license_plate(license_plate)
        if not plate_comp or len(plate_comp) < 3:
            raise ValidationError(_("Nomor polisi tidak valid. Masukkan minimal 3 karakter alfanumerik (mis. B 1234 XYZ)."))

        branch = self.env["workshop.branch"].browse(branch_id) if branch_id else self.env["workshop.branch"].get_default_branch()
        if not branch or not branch.exists():
            raise UserError(_("Cabang bengkel belum dikonfigurasi."))

        check_in_dt = check_in_dt or fields.Datetime.now()
        queue_date = branch.get_branch_today()

        # Edge Case E3: Nomor polisi sama check-in dua kali di hari yang sama
        existing = self.sudo().search(
            [
                ("branch_id", "=", branch.id),
                ("queue_date", "=", queue_date),
                ("plate_compact", "=", plate_comp),
                ("state", "not in", ["cancelled", "gate_out"]),
            ],
            limit=1,
        )
        if existing:
            raise UserError(
                _(
                    "Kendaraan %s sudah check-in hari ini dengan nomor antrian %s (Status: %s)."
                )
                % (
                    existing.license_plate,
                    existing.name,
                    dict(self._fields["state"].selection).get(existing.state, existing.state),
                )
            )

        connector = self.env["workshop.idms.connector"]
        queue_type = "non_booking"
        is_new_customer = False
        idms_sync_status = "synced"
        idms_last_error = False
        matched_reservation = None
        matched_vehicle = None

        try:
            matched_reservation = connector.inquiry_reservation(branch, plate_norm, check_in_dt=check_in_dt)
            if matched_reservation:
                queue_type = "booking"
                # Mark mock reservation checked in if applicable
                if matched_reservation.get("reservation_id"):
                    self.env["workshop.idms.reservation"].sudo().browse(
                        matched_reservation["reservation_id"]
                    ).write({"state": "checked_in"})
                # Also fetch last PKB / vehicle record if exists
                try:
                    matched_vehicle = connector.inquiry_vehicle_wo(branch, plate_norm)
                except WorkshopIdmsError:
                    matched_vehicle = None
            else:
                queue_type = "non_booking"
                matched_vehicle = connector.inquiry_vehicle_wo(branch, plate_norm)
                if not matched_vehicle:
                    # Edge Case E1: Customer Baru
                    is_new_customer = True
        except WorkshopIdmsError as exc:
            # Edge Case E7: API IDMS down / timeout -> tetap buat lokal sebagai Non-Booking / Belum Terverifikasi
            queue_type = "non_booking"
            idms_sync_status = "unverified"
            idms_last_error = str(exc)

        seq_num, queue_number = self._next_daily_sequence(branch, queue_date, queue_type)

        vals = {
            "name": queue_number,
            "branch_id": branch.id,
            "queue_date": queue_date,
            "sequence_number": seq_num,
            "queue_type": queue_type,
            "state": "check_in",
            "license_plate": plate_norm,
            "check_in_time": check_in_dt,
            "checked_in_by": self.env.uid,
            "is_new_customer": is_new_customer,
            "idms_sync_status": idms_sync_status,
            "idms_last_error": idms_last_error,
        }

        if matched_reservation:
            vals.update(
                {
                    "reservation_no": matched_reservation.get("reservation_no"),
                    "scheduled_arrival": matched_reservation.get("scheduled_arrival"),
                    "customer_name": matched_reservation.get("customer_name"),
                    "customer_phone": matched_reservation.get("customer_phone"),
                    "customer_type": matched_reservation.get("customer_type") or "retail",
                    "vehicle_brand": matched_reservation.get("vehicle_brand"),
                    "vehicle_model": matched_reservation.get("vehicle_model"),
                    "vehicle_year": matched_reservation.get("vehicle_year"),
                    "vehicle_color": matched_reservation.get("vehicle_color"),
                    "service_notes": matched_reservation.get("service_notes"),
                }
            )
        if matched_vehicle:
            vals.update(
                {
                    "customer_name": vals.get("customer_name") or matched_vehicle.get("customer_name"),
                    "customer_phone": vals.get("customer_phone") or matched_vehicle.get("customer_phone"),
                    "customer_type": vals.get("customer_type") or matched_vehicle.get("customer_type") or "retail",
                    "vehicle_brand": vals.get("vehicle_brand") or matched_vehicle.get("vehicle_brand"),
                    "vehicle_model": vals.get("vehicle_model") or matched_vehicle.get("vehicle_model"),
                    "vehicle_year": vals.get("vehicle_year") or matched_vehicle.get("vehicle_year"),
                    "vehicle_color": vals.get("vehicle_color") or matched_vehicle.get("vehicle_color"),
                    "last_pkb_number": matched_vehicle.get("last_pkb_number"),
                    "last_pkb_date": matched_vehicle.get("last_pkb_date"),
                }
            )

        ticket = self.create(vals)
        ticket._wsq_log(
            body=_("Check-In berhasil: Nomor Antrian <b>%s</b> (%s) untuk kendaraan <b>%s</b>.")
            % (
                ticket.name,
                "Booking" if ticket.queue_type == "booking" else "Non-Booking",
                ticket.license_plate,
            )
        )

        # Step 5: Kirim data antrian ke IDMS Service Queue
        ticket._sync_idms_service_queue("check_in")
        return ticket

    # -------------------------------------------------------------------------
    # STEP 7-8: PEMANGGILAN SA (DENGAN LOCKING E6 & PRIORITAS BOOKING)
    # -------------------------------------------------------------------------
    def _resolve_sa(self, sa_id=None, branch_id=None):
        SA = self.env["workshop.sa"]
        if sa_id:
            sa = SA.browse(sa_id)
            if not sa.exists() or not sa.active:
                raise UserError(_("Service Advisor tidak ditemukan atau tidak aktif."))
            return sa
        sa = SA.get_current_user_sa(branch_id=branch_id)
        if not sa:
            raise UserError(
                _(
                    "Akun Anda (%s) belum dihubungkan ke Master Service Advisor. "
                    "Silakan hubungi Admin/Kepala Bengkel untuk mengatur profil SA & Meja Anda."
                )
                % self.env.user.name
            )
        return sa

    def _validate_sa_booking_rule(self, sa):
        """Catatan Tambahan #1: SA bertanda 'Khusus Booking' hanya bisa memanggil Booking."""
        self.ensure_one()
        if sa.is_booking_only and self.queue_type != "booking":
            raise UserError(
                _(
                    "SA %s bertanda 'Khusus Booking' sehingga tidak dapat memanggil antrian Non-Booking (%s)."
                )
                % (sa.name, self.name)
            )

    @api.model
    def action_call_next(self, branch_id=None, sa_id=None):
        """
        Tombol 'Panggil Berikutnya' untuk SA:
        - Prioritas Booking (B-xxx) terlebih dahulu, baru Non-Booking (N-xxx)
        - Jika SA bertanda 'Khusus Booking', hanya mengambil antrian Booking
        - Edge Case E6: PostgreSQL FOR UPDATE SKIP LOCKED mencegah 2 SA mengambil tiket yang sama
        """
        self._ensure_not_admin_monitor()
        sa = self._resolve_sa(sa_id=sa_id, branch_id=branch_id)
        branch = sa.branch_id
        today = branch.get_branch_today()

        type_clause = "AND queue_type = 'booking'" if sa.is_booking_only else ""
        query = """
            SELECT id
            FROM workshop_queue_ticket
            WHERE branch_id = %s
              AND queue_date = %s
              AND state = 'check_in'
              {type_clause}
            ORDER BY priority_rank ASC, sequence_number ASC, id ASC
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        """.format(
            type_clause=type_clause
        )
        self.env.cr.execute(query, (branch.id, today))
        row = self.env.cr.fetchone()
        if not row:
            if sa.is_booking_only:
                raise UserError(_("Tidak ada antrian Booking yang menunggu saat ini."))
            raise UserError(_("Tidak ada antrian yang menunggu saat ini."))

        ticket = self.browse(row[0])
        return ticket._execute_call(sa)

    def action_call_ticket(self, sa_id=None):
        """
        SA memanggil nomor antrian tertentu secara langsung (dari daftar menunggu atau tidak hadir).
        Edge Case E6: PostgreSQL FOR UPDATE NOWAIT mencegah race condition dua SA mengklik nomor sama.
        """
        self.ensure_one()
        self._ensure_not_admin_monitor()
        sa = self._resolve_sa(sa_id=sa_id, branch_id=self.branch_id.id)
        self._validate_sa_booking_rule(sa)

        try:
            self.env.cr.execute(
                """
                SELECT id, state
                FROM workshop_queue_ticket
                WHERE id = %s
                FOR UPDATE NOWAIT
                """,
                (self.id,),
            )
            row = self.env.cr.fetchone()
        except psycopg2.errors.LockNotAvailable:
            raise UserError(
                _("Nomor antrian %s sedang diproses/dipanggil oleh SA lain secara bersamaan. Silakan pilih nomor lain.")
                % self.name
            )

        if not row or row[1] not in ("check_in", "absent"):
            raise UserError(
                _("Nomor antrian %s sudah tidak berstatus Menunggu / Tidak Hadir (Status saat ini: %s).")
                % (self.name, dict(self._fields["state"].selection).get(self.state, self.state))
            )
        return self._execute_call(sa)

    def _execute_call(self, sa):
        self.ensure_one()
        self._validate_sa_booking_rule(sa)
        now = fields.Datetime.now()
        vals = {
            "state": "called",
            "sa_id": sa.id,
            "counter_name": sa.counter_name,
            "last_called_time": now,
        }
        if not self.first_called_time:
            vals["first_called_time"] = now
        self.write(vals)
        self._wsq_log(
            body=_("Antrian <b>%s</b> dipanggil oleh SA <b>%s</b> (%s).")
            % (self.name, sa.name, sa.counter_name)
        )
        # Sync IDMS Service Queue (Catatan #9); Monitor TV membaca status via polling
        self._sync_idms_service_queue("called")
        return self

    def action_recall(self):
        """Panggil ulang customer (bisa dari status Dipanggil atau Tidak Hadir — E5)."""
        self.ensure_one()
        if self.state not in ("called", "absent"):
            raise UserError(_("Panggil ulang hanya dapat dilakukan untuk antrian berstatus Dipanggil atau Tidak Hadir."))
        if not self.sa_id:
            sa = self._resolve_sa(branch_id=self.branch_id.id)
            self._validate_sa_booking_rule(sa)
            self.write({"sa_id": sa.id, "counter_name": sa.counter_name})
        now = fields.Datetime.now()
        self.write(
            {
                "state": "called",
                "recall_count": self.recall_count + 1,
                "last_called_time": now,
            }
        )
        self._wsq_log(
            body=_("Panggil ulang ke-%d untuk antrian <b>%s</b> menuju <b>%s</b>.")
            % (self.recall_count, self.name, self.counter_name or "")
        )
        return True

    def action_mark_absent(self):
        """
        Edge Case E5 & Catatan #10: Customer tidak hadir saat dipanggil ->
        berstatus Tidak Hadir dan tetap bisa dipanggil ulang sampai jam tutup bengkel (17:00),
        lalu otomatis No Show via cron.
        """
        self.ensure_one()
        if self.state != "called":
            raise UserError(_("Hanya antrian berstatus Dipanggil yang dapat ditandai Tidak Hadir."))
        self.write(
            {
                "state": "absent",
                "absent_count": self.absent_count + 1,
            }
        )
        self._wsq_log(
            body=_(
                "Customer tidak hadir saat dipanggil (ke-%d). Antrian tetap dapat dipanggil ulang hingga jam tutup bengkel."
            )
            % self.absent_count
        )
        self._sync_idms_service_queue("absent")
        return True

    # -------------------------------------------------------------------------
    # STEP 10-11: MULAI LAYANI -> FINISH -> COUNTER CALL -> LUNAS -> GATE OUT
    # -------------------------------------------------------------------------
    def action_start_service(self):
        """Step 10: Customer hadir di meja SA -> Mulai Layani (On Progress / penerimaan PKB)."""
        self.ensure_one()
        if self.state not in ("called", "absent"):
            raise UserError(_("Mulai Layani hanya dapat dilakukan dari status Dipanggil atau Tidak Hadir."))
        now = fields.Datetime.now()
        vals = {
            "state": "in_progress",
            "service_start_time": now,
        }
        if not self.sa_id:
            sa = self._resolve_sa(branch_id=self.branch_id.id)
            vals.update({"sa_id": sa.id, "counter_name": sa.counter_name})
        if not self.current_pkb_number:
            vals["current_pkb_number"] = "PKB-%s-%s" % (
                self.queue_date.strftime("%Y%m%d"),
                self.name.replace("-", ""),
            )
        self.write(vals)
        self._wsq_log(
            body=_("Penerimaan & layanan dimulai oleh SA <b>%s</b> (PKB: %s).")
            % (self.sa_id.name if self.sa_id else "-", self.current_pkb_number)
        )
        self._sync_idms_service_queue("in_progress")
        return True

    def action_finish_service(self):
        """Step 11 & Catatan #5: Pekerjaan bengkel selesai -> status Finish."""
        self.ensure_one()
        if self.state != "in_progress":
            raise UserError(_("Hanya antrian berstatus On Progress yang dapat diselesaikan (Finish)."))
        now = fields.Datetime.now()
        self.write(
            {
                "state": "finish",
                "service_end_time": now,
            }
        )
        self._wsq_log(
            body=_("Pekerjaan bengkel selesai (Finish). Durasi layanan: %.1f menit.") % self.service_minutes
        )
        self._sync_idms_service_queue("finish")
        return True

    def action_counter_call(self):
        """Catatan #5: SA menekan Counter Call untuk memanggil customer ke kasir (tampil di Monitor TV)."""
        self.ensure_one()
        if self.state != "finish":
            raise UserError(_("Counter Call ke kasir hanya dapat dilakukan setelah antrian berstatus Finish."))
        self.write(
            {
                "counter_called": True,
                "counter_call_time": fields.Datetime.now(),
            }
        )
        self._wsq_log(body=_("Counter Call dipicu: Customer dipanggil ke kasir untuk pembayaran."))
        return True

    def action_mark_paid(self):
        """
        Catatan #6: Tandai pembayaran PKB lunas & generate QR Gate Pass unik.
        (Di produksi bisa dipicu oleh webhook/callback kasir IDMS; di sini juga tersedia tombol konfirmasi lunas).
        """
        self.ensure_one()
        if self.state not in ("finish", "in_progress"):
            raise UserError(_("Pembayaran hanya dapat dikonfirmasi saat antrian On Progress atau Finish."))
        token = self.gate_pass_token or ("GP-%s-%s" % (self.name, uuid.uuid4().hex[:10].upper()))
        self.write(
            {
                "payment_status": "paid",
                "payment_paid_time": fields.Datetime.now(),
                "gate_pass_token": token,
            }
        )
        # Update mock IDMS vehicle payment status if matching record exists
        vehicle = self.env["workshop.idms.vehicle"].sudo().search(
            [("branch_id", "=", self.branch_id.id), ("plate_compact", "=", self.plate_compact)],
            limit=1,
        )
        if vehicle:
            vehicle.write({"pkb_payment_status": "paid"})
        self._wsq_log(
            body=_("Pembayaran PKB lunas. QR Gate Pass diterbitkan dengan kode <b>%s</b>.") % token
        )
        self._sync_idms_service_queue("paid")
        return True

    def action_open_gate_pass(self):
        self.ensure_one()
        if not self.gate_pass_token:
            raise UserError(_("QR Gate Pass belum diterbitkan. Pastikan pembayaran sudah lunas terlebih dahulu."))
        return {
            "type": "ir.actions.act_url",
            "url": "/workshop_queue/gate_pass/%s" % self.gate_pass_token,
            "target": "new",
        }

    @api.model
    def action_gate_out(self, branch_id=None, qr_token=None, license_plate=None):
        """
        Catatan #6 & Flow Diagram Gate Out:
        - Security scan QR Gate Pass (Retail) atau input nomor polisi (Fleet / Retail)
        - Cek PKB di IDMS:
          * Fleet: boleh keluar tanpa lunas
          * Retail: wajib lunas (dan QR Gate Pass valid jika scan QR); jika belum lunas -> TOLAK, arahkan ke kasir
        """
        qr_token = (qr_token or "").strip()
        plate_comp = compact_license_plate(license_plate or "")
        if not qr_token and not plate_comp:
            raise ValidationError(_("Masukkan Nomor Polisi atau scan QR Gate Pass untuk proses Gate Out."))

        domain = [("state", "not in", ["gate_out", "cancelled", "no_show"])]
        if branch_id:
            domain.append(("branch_id", "=", branch_id))

        ticket = self.env["workshop.queue.ticket"]
        if qr_token:
            ticket = self.sudo().search(domain + [("gate_pass_token", "=", qr_token)], limit=1)
            if not ticket:
                raise UserError(_("QR Gate Pass '%s' tidak valid atau kendaraan sudah Gate Out.") % qr_token)
        else:
            ticket = self.sudo().search(
                domain + [("plate_compact", "=", plate_comp)],
                order="queue_date desc, id desc",
                limit=1,
            )
            if not ticket:
                raise UserError(
                    _("Tidak ditemukan antrian aktif untuk nomor polisi %s.") % normalize_license_plate(license_plate)
                )

        if ticket.state not in ("finish", "in_progress"):
            raise UserError(
                _("Kendaraan %s (%s) belum menyelesaikan layanan bengkel (Status: %s).")
                % (
                    ticket.license_plate,
                    ticket.name,
                    dict(self._fields["state"].selection).get(ticket.state, ticket.state),
                )
            )

        # Cek PKB di IDMS
        pkb_info = self.env["workshop.idms.connector"].check_pkb_gate_out(
            ticket.branch_id, ticket, ticket.license_plate
        )
        cust_type = pkb_info.get("customer_type", ticket.customer_type)
        pay_status = pkb_info.get("payment_status", ticket.payment_status)

        if cust_type == "retail" and pay_status != "paid":
            raise UserError(
                _(
                    "CHECK OUT DITOLAK! Customer Retail (%s - %s) belum melunasi pembayaran PKB. "
                    "Silakan arahkan customer ke kasir terlebih dahulu."
                )
                % (ticket.name, ticket.license_plate)
            )

        ticket.write(
            {
                "state": "gate_out",
                "gate_out_time": fields.Datetime.now(),
                "checked_out_by": self.env.uid,
                "payment_status": pay_status,
                "customer_type": cust_type,
            }
        )
        method_label = "Scan QR Gate Pass" if qr_token else "Input Nomor Polisi (%s)" % cust_type.upper()
        ticket._wsq_log(
            body=_("Kendaraan <b>%s</b> (%s) berhasil <b>Gate Out</b> melalui %s.")
            % (ticket.license_plate, ticket.name, method_label)
        )
        ticket._sync_idms_service_queue("gate_out")
        return ticket

    # -------------------------------------------------------------------------
    # EDGE CASES: E4 (EDIT NOPOL), E8 (TRANSFER SA), E7 (RETRY IDMS), CANCEL
    # -------------------------------------------------------------------------
    def action_update_plate(self, new_plate, reason=None):
        """Edge Case E4: Edit nopol hanya boleh sebelum dipanggil; perubahan dicatat di audit log."""
        self.ensure_one()
        if self.state != "check_in":
            raise UserError(
                _("Nomor polisi hanya dapat diubah sebelum antrian dipanggil (status Check In / Menunggu).")
            )
        new_norm = normalize_license_plate(new_plate)
        new_comp = compact_license_plate(new_plate)
        if not new_comp or len(new_comp) < 3:
            raise ValidationError(_("Nomor polisi baru tidak valid."))
        if new_comp == self.plate_compact:
            return self

        # Check E3 duplicate with the corrected plate
        dup = self.sudo().search(
            [
                ("id", "!=", self.id),
                ("branch_id", "=", self.branch_id.id),
                ("queue_date", "=", self.queue_date),
                ("plate_compact", "=", new_comp),
                ("state", "not in", ["cancelled", "gate_out"]),
            ],
            limit=1,
        )
        if dup:
            raise UserError(
                _("Nomor polisi %s sudah terdaftar pada antrian aktif %s hari ini.")
                % (new_norm, dup.name)
            )

        old_plate = self.license_plate
        self.write({"license_plate": new_norm})
        self._log_audit(
            action_type="edit_plate",
            old_value=old_plate,
            new_value=new_norm,
            reason=reason or "Koreksi salah ketik nomor polisi",
        )
        self._wsq_log(
            body=_("Audit Log E4 — Nomor polisi diubah dari <b>%s</b> menjadi <b>%s</b>. Alasan: %s")
            % (old_plate, new_norm, reason or "-")
        )
        self._sync_idms_service_queue("plate_corrected")
        return self

    def action_transfer_sa(self, target_sa_id, reason=None):
        """Edge Case E8: Transfer antrian ke SA lain."""
        self.ensure_one()
        if self.state not in ("called", "absent", "in_progress", "finish"):
            raise UserError(_("Transfer SA hanya dapat dilakukan untuk antrian yang sudah ditangani SA."))
        target_sa = self.env["workshop.sa"].browse(target_sa_id)
        if not target_sa.exists() or not target_sa.active:
            raise UserError(_("SA tujuan tidak valid atau tidak aktif."))
        if target_sa.branch_id != self.branch_id:
            raise UserError(_("SA tujuan harus berada pada cabang yang sama."))
        self._validate_sa_booking_rule(target_sa)

        old_sa_label = "%s (%s)" % (self.sa_id.name, self.counter_name) if self.sa_id else "-"
        new_sa_label = "%s (%s)" % (target_sa.name, target_sa.counter_name)
        self.write(
            {
                "sa_id": target_sa.id,
                "counter_name": target_sa.counter_name,
            }
        )
        self._log_audit(
            action_type="transfer_sa",
            old_value=old_sa_label,
            new_value=new_sa_label,
            reason=reason or "Transfer SA",
        )
        self._wsq_log(
            body=_("Audit Log E8 — Antrian ditransfer dari <b>%s</b> ke <b>%s</b>. Alasan: %s")
            % (old_sa_label, new_sa_label, reason or "-")
        )
        self._sync_idms_service_queue("transfer_sa")
        return self

    def action_cancel(self, reason=None):
        """Batalkan antrian (customer pulang / salah input)."""
        for rec in self:
            if rec.state not in ("check_in", "called", "absent"):
                raise UserError(
                    _("Antrian %s dengan status %s tidak dapat dibatalkan.") % (rec.name, rec.state)
                )
            rec.write(
                {
                    "state": "cancelled",
                    "cancel_reason": reason or "Dibatalkan oleh petugas",
                }
            )
            rec._wsq_log(body=_("Antrian dibatalkan. Alasan: %s") % (reason or "-"))
            rec._sync_idms_service_queue("cancelled")
        return True

    def action_retry_idms_sync(self):
        """Edge Case E7: Re-verifikasi & sinkron ulang ke IDMS untuk tiket yang dibuat saat IDMS down."""
        connector = self.env["workshop.idms.connector"]
        synced_count = 0
        for rec in self:
            # Re-verify vehicle/reservation info if ticket was created unverified
            if rec.idms_sync_status == "unverified":
                try:
                    res = connector.inquiry_reservation(
                        rec.branch_id, rec.license_plate, check_in_dt=rec.check_in_time
                    )
                    veh = connector.inquiry_vehicle_wo(rec.branch_id, rec.license_plate)
                    update_vals = {"idms_last_error": False}
                    if res:
                        update_vals.update(
                            {
                                "reservation_no": res.get("reservation_no"),
                                "scheduled_arrival": res.get("scheduled_arrival"),
                                "customer_name": rec.customer_name or res.get("customer_name"),
                                "customer_phone": rec.customer_phone or res.get("customer_phone"),
                                "customer_type": res.get("customer_type") or rec.customer_type,
                                "vehicle_brand": rec.vehicle_brand or res.get("vehicle_brand"),
                                "vehicle_model": rec.vehicle_model or res.get("vehicle_model"),
                                "is_new_customer": False,
                            }
                        )
                    elif veh:
                        update_vals.update(
                            {
                                "customer_name": rec.customer_name or veh.get("customer_name"),
                                "customer_phone": rec.customer_phone or veh.get("customer_phone"),
                                "customer_type": veh.get("customer_type") or rec.customer_type,
                                "vehicle_brand": rec.vehicle_brand or veh.get("vehicle_brand"),
                                "vehicle_model": rec.vehicle_model or veh.get("vehicle_model"),
                                "last_pkb_number": veh.get("last_pkb_number"),
                                "last_pkb_date": veh.get("last_pkb_date"),
                                "is_new_customer": False,
                            }
                        )
                    else:
                        update_vals["is_new_customer"] = True
                    rec.write(update_vals)
                except WorkshopIdmsError as exc:
                    rec.write({"idms_last_error": str(exc)})
                    continue

            ok, err = connector.push_service_queue(rec, event_type="retry_sync")
            if ok:
                rec.write({"idms_sync_status": "synced", "idms_last_error": False})
                rec._wsq_log(body=_("Sinkronisasi ulang IDMS Service Queue berhasil."))
                synced_count += 1
            else:
                rec.write({"idms_last_error": err})
        return synced_count

    # -------------------------------------------------------------------------
    # SCHEDULED ACTIONS (CRON): E5 (AUTO NO SHOW), E9 (RESET 00:00), E7 (SYNC)
    # -------------------------------------------------------------------------
    @api.model
    def cron_auto_no_show(self):
        """
        Edge Case E5 & Catatan #10:
        Cek setiap cabang — jika waktu lokal cabang >= jam tutup bengkel (default 17:00),
        ubah antrian hari ini yang berstatus Tidak Hadir atau Dipanggil (belum dilayani) menjadi No Show.
        """
        branches = self.env["workshop.branch"].search([("active", "=", True)])
        total_updated = 0
        for branch in branches:
            now_local = branch.get_branch_now()
            current_hour_float = now_local.hour + (now_local.minute / 60.0)
            if current_hour_float >= branch.closing_hour:
                today = now_local.date()
                tickets = self.search(
                    [
                        ("branch_id", "=", branch.id),
                        ("queue_date", "=", today),
                        ("state", "in", ["absent", "called"]),
                    ]
                )
                for ticket in tickets:
                    ticket.write(
                        {
                            "state": "no_show",
                            "cancel_reason": _("Otomatis No Show melewati jam tutup bengkel (%.2f).")
                            % branch.closing_hour,
                        }
                    )
                    ticket._wsq_log(
                        body=_("Status diubah otomatis menjadi <b>No Show</b> karena melewati jam tutup bengkel.")
                    )
                    ticket._sync_idms_service_queue("no_show")
                    total_updated += 1
        return total_updated

    @api.model
    def cron_daily_reset(self):
        """
        Step 12 & Edge Case E9:
        Dijalankan pukul 00:00 — menutup otomatis antrian hari sebelumnya yang masih
        Menunggu/Dipanggil/Tidak Hadir sebagai Batal / Tidak Terlayani untuk laporan.
        Nomor antrian hari baru otomatis reset mulai dari B-001 dan N-001 berdasarkan queue_date.
        """
        branches = self.env["workshop.branch"].search([("active", "=", True)])
        total_closed = 0
        for branch in branches:
            today = branch.get_branch_today()
            leftover = self.search(
                [
                    ("branch_id", "=", branch.id),
                    ("queue_date", "<", today),
                    ("state", "in", ["check_in", "called", "absent"]),
                ]
            )
            for ticket in leftover:
                ticket.write(
                    {
                        "state": "cancelled",
                        "cancel_reason": _("Ditutup otomatis saat reset harian 00:00 (Tidak Terlayani)"),
                    }
                )
                ticket._wsq_log(
                    body=_("Ditutup otomatis sebagai <b>Batal / Tidak Terlayani</b> saat reset antrian harian.")
                )
                ticket._sync_idms_service_queue("daily_reset_cancel")
                total_closed += 1
        return total_closed

    @api.model
    def cron_retry_idms_sync(self):
        """Edge Case E7: Sinkron ulang otomatis untuk antrian yang dibuat saat IDMS down/timeout."""
        pending_tickets = self.search(
            [("idms_sync_status", "in", ["unverified", "sync_pending"])],
            limit=50,
        )
        if not pending_tickets:
            return 0
        return pending_tickets.action_retry_idms_sync()

    # -------------------------------------------------------------------------
    # WIZARD TRIGGERS FROM FORM VIEW
    # -------------------------------------------------------------------------
    def action_open_transfer_wizard(self):
        self.ensure_one()
        return {
            "name": _("Transfer Antrian ke SA Lain"),
            "type": "ir.actions.act_window",
            "res_model": "workshop.transfer.sa.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_ticket_id": self.id,
                "default_branch_id": self.branch_id.id,
            },
        }

    def action_open_edit_plate_wizard(self):
        self.ensure_one()
        if self.state != "check_in":
            raise UserError(_("Nomor polisi hanya dapat diedit sebelum dipanggil (status Check In)."))
        return {
            "name": _("Edit Nomor Polisi (Audit Log)"),
            "type": "ir.actions.act_window",
            "res_model": "workshop.edit.plate.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_ticket_id": self.id,
                "default_new_license_plate": self.license_plate,
            },
        }


class WorkshopQueueAuditLog(models.Model):
    """Immutable audit log for E4 (edit nopol) & E8 (transfer SA)."""

    _name = "workshop.queue.audit.log"
    _description = "Audit Log Antrian Service Bengkel"
    _order = "create_date desc, id desc"

    ticket_id = fields.Many2one("workshop.queue.ticket", string="Tiket Antrian", required=True, ondelete="cascade")
    branch_id = fields.Many2one("workshop.branch", string="Cabang", required=True, ondelete="cascade")
    action_type = fields.Selection(
        [
            ("edit_plate", "Edit Nomor Polisi (E4)"),
            ("transfer_sa", "Transfer SA (E8)"),
            ("other", "Lainnya"),
        ],
        string="Jenis Perubahan",
        required=True,
    )
    old_value = fields.Char(string="Nilai Sebelumnya")
    new_value = fields.Char(string="Nilai Baru")
    reason = fields.Text(string="Alasan / Catatan")
    user_id = fields.Many2one("res.users", string="Diubah Oleh", required=True, default=lambda self: self.env.user)
