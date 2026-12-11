# -*- coding: utf-8 -*-
from odoo import fields, models, _


class WorkshopGateOutWizard(models.TransientModel):
    _name = "workshop.gate.out.wizard"
    _description = "Wizard Check Out / Gate Out Kendaraan (Security)"

    branch_id = fields.Many2one(
        "workshop.branch",
        string="Cabang",
        required=True,
        default=lambda self: self.env["workshop.branch"].get_default_branch(),
    )
    mode = fields.Selection(
        [
            ("plate", "Input Nomor Polisi (Fleet / Retail Lunas)"),
            ("qr", "Kode QR Gate Pass (Retail Lunas)"),
        ],
        string="Metode Gate Out",
        default="plate",
        required=True,
    )
    license_plate = fields.Char(string="Nomor Polisi")
    qr_token = fields.Char(string="Token QR Gate Pass")

    def action_confirm_gate_out(self):
        self.ensure_one()
        ticket = self.env["workshop.queue.ticket"].action_gate_out(
            branch_id=self.branch_id.id,
            qr_token=self.qr_token if self.mode == "qr" else None,
            license_plate=self.license_plate if self.mode == "plate" else None,
        )
        return {
            "name": _("Gate Out Berhasil - %s") % ticket.name,
            "type": "ir.actions.act_window",
            "res_model": "workshop.queue.ticket",
            "res_id": ticket.id,
            "view_mode": "form",
            "target": "current",
        }
