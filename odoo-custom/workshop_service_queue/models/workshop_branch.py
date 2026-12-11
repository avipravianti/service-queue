# -*- coding: utf-8 -*-
import pytz
from datetime import datetime
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class WorkshopBranch(models.Model):
    _name = "workshop.branch"
    _description = "Cabang Bengkel & Konfigurasi Antrian"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    name = fields.Char(string="Nama Cabang", required=True, tracking=True)
    code = fields.Char(string="Kode Cabang", required=True, tracking=True)
    address = fields.Text(string="Alamat")
    phone = fields.Char(string="Telepon")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        "res.company",
        string="Perusahaan",
        default=lambda self: self.env.company,
    )

    # Aturan Operasional & Antrian
    timezone = fields.Selection(
        selection=lambda self: [(tz, tz) for tz in pytz.common_timezones],
        string="Zona Waktu",
        default="Asia/Jakarta",
        required=True,
    )
    opening_hour = fields.Float(
        string="Jam Buka Bengkel",
        default=8.0,
        help="Format jam desimal, misal 8.0 = 08:00.",
    )
    closing_hour = fields.Float(
        string="Jam Tutup Bengkel (Auto No Show)",
        default=17.0,
        tracking=True,
        help="Antrian berstatus Tidak Hadir/Dipanggil yang belum dilayani melewati jam ini otomatis berubah menjadi No Show (default 17:00).",
    )
    booking_tolerance_days = fields.Integer(
        string="Toleransi Hari Booking (Hari)",
        default=0,
        tracking=True,
        help="Nilai 0 = tanpa batas (reservasi tanggal kapan pun dianggap Booking). Nilai 1 sampai 7 = batas ±hari sebelum/sesudah tanggal booking.",
    )
    max_recall_count = fields.Integer(
        string="Maksimal Panggil Ulang",
        default=3,
        help="Jumlah maksimal panggil ulang yang disarankan sebelum ditandai Tidak Hadir.",
    )
    monitor_count = fields.Integer(
        string="Jumlah Monitor TV",
        default=2,
        help="Catatan jumlah layar monitor TV pada cabang (mis. 2 monitor: depan meja SA dan ruang tunggu).",
    )

    # Pengaturan Integrasi IDMS
    idms_mode = fields.Selection(
        [
            ("mock", "Mockup Data Contoh (Local Odoo)"),
            ("live", "Live API IDMS (REST HTTP)"),
        ],
        string="Mode Integrasi IDMS",
        default="mock",
        required=True,
        tracking=True,
    )
    idms_simulate_down = fields.Boolean(
        string="Simulasikan API IDMS Down/Timeout (Test E7)",
        default=False,
        tracking=True,
        help="Aktifkan untuk menguji skenario Edge Case E7: API IDMS down/timeout, antrian tetap dibuat lokal dengan status Belum Terverifikasi dan disinkron ulang otomatis.",
    )
    idms_base_url = fields.Char(
        string="IDMS Base URL",
        default="https://api-idms.example.local/v1",
    )
    idms_api_key = fields.Char(string="IDMS API Key")
    idms_timeout_seconds = fields.Integer(
        string="Timeout API IDMS (Detik)",
        default=5,
    )

    # Relasi & Statistik
    sa_ids = fields.One2many("workshop.sa", "branch_id", string="Daftar Service Advisor")
    sa_count = fields.Integer(
        string="Jumlah SA Aktif",
        compute="_compute_stats",
    )
    today_ticket_count = fields.Integer(
        string="Antrian Hari Ini",
        compute="_compute_stats",
    )
    today_waiting_count = fields.Integer(
        string="Menunggu Hari Ini",
        compute="_compute_stats",
    )

    _sql_constraints = [
        ("code_uniq", "unique(code)", "Kode cabang harus unik!"),
    ]

    @api.constrains("booking_tolerance_days")
    def _check_booking_tolerance_days(self):
        for rec in self:
            if rec.booking_tolerance_days < 0 or rec.booking_tolerance_days > 7:
                raise ValidationError(
                    _("Toleransi hari booking harus bernilai antara 0 (tanpa batas) sampai 7 hari.")
                )

    @api.constrains("closing_hour", "opening_hour")
    def _check_hours(self):
        for rec in self:
            if not (0.0 <= rec.opening_hour <= 24.0) or not (0.0 <= rec.closing_hour <= 24.0):
                raise ValidationError(_("Jam buka dan jam tutup harus berada pada rentang 00:00 - 24:00."))

    def _compute_stats(self):
        Ticket = self.env["workshop.queue.ticket"]
        for rec in self:
            today = rec.get_branch_today()
            rec.sa_count = len(rec.sa_ids.filtered("active"))
            rec.today_ticket_count = Ticket.search_count(
                [("branch_id", "=", rec.id), ("queue_date", "=", today)]
            )
            rec.today_waiting_count = Ticket.search_count(
                [
                    ("branch_id", "=", rec.id),
                    ("queue_date", "=", today),
                    ("state", "in", ["check_in", "absent"]),
                ]
            )

    def get_branch_now(self):
        """Return timezone-aware current datetime in branch timezone."""
        self.ensure_one()
        tz = pytz.timezone(self.timezone or "Asia/Jakarta")
        utc_now = pytz.UTC.localize(fields.Datetime.now())
        return utc_now.astimezone(tz)

    def get_branch_today(self):
        """Return current date in branch timezone (used for daily queue numbering & reset)."""
        self.ensure_one()
        return self.get_branch_now().date()

    def get_default_branch(self):
        """Return default active branch for current user or first active branch."""
        sa = self.env["workshop.sa"].search(
            [("user_id", "=", self.env.uid), ("active", "=", True)], limit=1
        )
        if sa and sa.branch_id:
            return sa.branch_id
        return self.search([("active", "=", True)], limit=1)

    def action_open_tv_display(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": "/workshop_queue/tv/%d" % self.id,
            "target": "new",
        }

    def action_view_today_tickets(self):
        self.ensure_one()
        today = self.get_branch_today()
        return {
            "name": _("Antrian Hari Ini - %s") % self.name,
            "type": "ir.actions.act_window",
            "res_model": "workshop.queue.ticket",
            "view_mode": "kanban,tree,form,pivot,graph",
            "domain": [("branch_id", "=", self.id), ("queue_date", "=", today)],
            "context": {"default_branch_id": self.id},
        }
