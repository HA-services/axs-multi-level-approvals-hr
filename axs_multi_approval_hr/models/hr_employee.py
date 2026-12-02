from odoo import _, fields, models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    axs_approval_count = fields.Integer(string='Approval Requests', compute='_compute_axs_approval_count',
                                        groups='axs_multi_approval.group_approval_user')

    def _compute_axs_approval_count(self):
        Request = self.env['axs.approval.request']
        counts = {}
        for request in Request.search_read([('employee_id', 'in', self.ids)], ['employee_id']):
            counts[request['employee_id'][0]] = counts.get(request['employee_id'][0], 0) + 1
        for employee in self:
            employee.axs_approval_count = counts.get(employee.id, 0)

    def action_axs_approval_requests(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('axs_multi_approval.action_approval_request_all')
        action.update({
            'name': _('Approval Requests of %s') % self.name,
            'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id},
        })
        return action
