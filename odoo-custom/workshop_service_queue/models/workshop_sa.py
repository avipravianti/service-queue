# -*- coding: utf-8 -*-
from odoo import api, fields, models, _


class WorkshopSA(models.Model):
    _name = "workshop.sa"
    _description = "Master Service Advisor & Counter"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "branch_id, counter_number, name"

    name = fields.Char(string="Nama Service Advisor", required=True, tracking=True)
    code = fields.Char(string="Kode SA", required=True, tracking=True)
    branch_id = fields.Many2one(
        "workshop.branch",
        string="Cabang",
        required=True,
        ondelete="restrict",
        default=lambda self: self.env["workshop.branch"].get_default_branch(),
        tracking=True,
    )
    user_id = fields.Many2one(
        "res.users",
        string="Akun Login Odoo",
        required=True,
        tracking=True,
        help="User Odoo yang login untuk SA ini. Saat SA memanggil antrian, tiket otomatis ter-assign ke SA ini.",
    )
    counter_number = fields.Integer(
        string="Nomor Meja / Counter",
        required=True,
        default=1,
        tracking=True,
    )
    counter_name = fields.Char(
        string="Label Meja / Counter",
        required=True,
        default="Meja 1",
        tracking=True,
        help="Label yang ditampilkan di Monitor TV (mis. Meja 1, Meja 2).",
    )
    is_booking_only = fields.Boolean(
        string="Khusus Booking",
        default=False,
        tracking=True,
        help="Jika aktif, SA ini hanya dapat memanggil antrian bertipe Booking (B-xxx) sesuai aturan prioritas bengkel.",
    )
    is_online = fields.Boolean(
        string="Status Bertugas (Online)",
        default=True,
        tracking=True,
    )
    active = fields.Boolean(default=True)

    # KPI Hari Ini
    current_ticket_id = fields.Many2one(
        "workshop.queue.ticket",
        string="Antrian Sedang Ditangani",
        compute="_compute_today_kpi",
    )
    today_handled_count = fields.Integer(
        string="Dilayani Hari Ini",
        compute="_compute_today_kpi",
    )
    today_avg_wait_minutes = fields.Float(
        string="Rata-rata Waktu Tunggu (Menit)",
        compute="_compute_today_kpi",
        digits=(10, 1),
    )
    today_avg_service_minutes = fields.Float(
        string="Rata-rata Waktu Layanan (Menit)",
        compute="_compute_today_kpi",
        digits=(10, 1),
    )

    _sql_constraints = [
        (
            "branch_user_uniq",
            "unique(branch_id, user_id)",
            "User Odoo ini sudah terdaftar sebagai Service Advisor di cabang tersebut!",
        ),
        (
            "branch_counter_uniq",
            "unique(branch_id, counter_number)",
            "Nomor meja/counter tidak boleh duplikat di cabang yang sama!",
        ),
    ]

    @api.onchange("counter_number")
    def _onchange_counter_number(self):
        if self.counter_number and (not self.counter_name or self.counter_name.startswith("Meja ")):
            self.counter_name = "Meja %d" % self.counter_number

    def _compute_today_kpi(self):
        Ticket = self.env["workshop.queue.ticket"]
        for rec in self:
            today = rec.branch_id.get_branch_today() if rec.branch_id else fields.Date.context_today(self)
            tickets = Ticket.search(
                [
                    ("sa_id", "=", rec.id),
                    ("queue_date", "=", today),
                ]
            )
            active_ticket = tickets.filtered(lambda t: t.state in ("called", "in_progress"))[:1]
            handled = tickets.filtered(lambda t: t.state in ("in_progress", "finish", "gate_out"))
            rec.current_ticket_id = active_ticket.id if active_ticket else False
            rec.today_handled_count = len(handled)
            wait_vals = [t.waiting_minutes for t in handled if t.waiting_minutes > 0]
            svc_vals = [t.service_minutes for t in handled if t.service_minutes > 0]
            rec.today_avg_wait_minutes = sum(wait_vals) / len(wait_vals) if wait_vals else 0.0
            rec.today_avg_service_minutes = sum(svc_vals) / len(svc_vals) if svc_vals else 0.0

    def get_current_user_sa(self, branch_id=None):
        """Find active SA profile linked to current logged-in user."""
        domain = [("user_id", "=", self.env.uid), ("active", "=", True)]
        if branch_id:
            domain.append(("branch_id", "=", branch_id))
        return self.search(domain, limit=1)
