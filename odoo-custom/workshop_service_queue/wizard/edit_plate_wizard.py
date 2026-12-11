# -*- coding: utf-8 -*-
from odoo import fields, models, _


class WorkshopEditPlateWizard(models.TransientModel):
    _name = "workshop.edit.plate.wizard"
    _description = "Wizard Edit Nomor Polisi Sebelum Dipanggil (E4)"

    ticket_id = fields.Many2one("workshop.queue.ticket", string="Tiket Antrian", required=True, readonly=True)
    old_license_plate = fields.Char(
        string="Nomor Polisi Lama",
        related="ticket_id.license_plate",
        readonly=True,
    )
    new_license_plate = fields.Char(string="Nomor Polisi Baru", required=True)
    reason = fields.Text(
        string="Alasan Koreksi (Audit Log)",
        required=True,
        default="Salah ketik nomor polisi saat check-in",
    )

    def action_confirm_edit_plate(self):
        self.ensure_one()
        self.ticket_id.action_update_plate(self.new_license_plate, reason=self.reason)
        return {"type": "ir.actions.act_window_close"}
