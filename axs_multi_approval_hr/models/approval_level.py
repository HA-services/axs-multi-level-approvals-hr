from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# approver kinds that come from the employee of the request: the users of the level are their fallback
EMPLOYEE_KINDS = ('manager', 'coach', 'department_manager', 'manager_2', 'manager_chain', 'upper_department')
NEW_KINDS = [
    ('manager_2', "Manager's manager"),
    ('manager_chain', 'Managers up the hierarchy'),
    ('upper_department', 'Manager of the parent department'),
    ('department_of', 'Manager of a chosen department'),
    ('job', 'Employees in a job position'),
]


class AxsApprovalType(models.Model):
    _inherit = 'axs.approval.type'

    skip_repeated = fields.Boolean(
        string='Skip Repeated Approvers',
        help='When someone already approved an earlier level of the same request, their approval counts again at '
             'the next levels, without asking them twice.')


class AxsApprovalLevel(models.Model):
    _inherit = 'axs.approval.level'

    approver_kind = fields.Selection(selection_add=NEW_KINDS, ondelete={key: 'set default' for key, _l in NEW_KINDS})
    chain_depth = fields.Integer(string='Hierarchy Levels', default=2,
                                 help='Number of managers asked up the hierarchy, starting with the line manager.')
    department_id = fields.Many2one('hr.department', string='Department')
    job_id = fields.Many2one('hr.job', string='Job Position')
    uses_fallback = fields.Boolean(compute='_compute_uses_fallback')

    _sql_constraints = [
        ('chain_depth_range', 'CHECK(chain_depth >= 1 AND chain_depth <= 10)',
         'The hierarchy levels must be between 1 and 10.'),
    ]

    @api.depends('approver_kind')
    def _compute_uses_fallback(self):
        for level in self:
            level.uses_fallback = level.approver_kind in EMPLOYEE_KINDS + ('department_of', 'job')

    @api.constrains('approver_kind', 'department_id', 'job_id')
    def _check_hr_approvers(self):
        for level in self:
            if level.approver_kind == 'department_of' and not level.department_id:
                raise ValidationError(_('Choose the department of the level "%s".') % level.name)
            if level.approver_kind == 'job' and not level.job_id:
                raise ValidationError(_('Choose the job position of the level "%s".') % level.name)

    @staticmethod
    def _axs_user(employee):
        user = employee.user_id
        return user if user and user.active and not user.share else user.browse()

    def _axs_approvers(self, request):
        """Employee-based approvers come from the employee of the request (the requester's by default).

        When they are missing (no manager, no coach, no department...), the users of the level are asked instead.
        """
        self.ensure_one()
        kind = self.approver_kind
        Users = self.env['res.users']
        if kind not in EMPLOYEE_KINDS + ('department_of', 'job'):
            return super()._axs_approvers(request)
        employee = request.sudo()._axs_hr_employee()
        users = Users
        if kind == 'manager':
            users = self._axs_user(employee.parent_id)
        elif kind == 'coach':
            users = self._axs_user(employee.coach_id)
        elif kind == 'department_manager':
            users = self._axs_user(employee.department_id.manager_id)
        elif kind == 'manager_2':
            users = self._axs_user(employee.parent_id.parent_id)
        elif kind == 'manager_chain':
            current, seen = employee.parent_id, set()
            for _step in range(self.chain_depth):
                if not current or current.id in seen:
                    break
                seen.add(current.id)
                users |= self._axs_user(current)
                current = current.parent_id
        elif kind == 'upper_department':
            users = self._axs_user(employee.department_id.parent_id.manager_id)
        elif kind == 'department_of':
            users = self._axs_user(self.department_id.sudo().manager_id)
        elif kind == 'job':
            employees = self.env['hr.employee'].sudo().search([
                ('job_id', '=', self.job_id.id),
                '|', ('company_id', '=', False), ('company_id', '=', request.company_id.id)])
            for emp in employees:
                users |= self._axs_user(emp)
        users = users.filtered(lambda u: u.active and not u.share)
        if not request.type_id.sudo().requester_can_approve:
            users -= request.user_id
        if not users:
            users = self.user_ids.filtered(lambda u: u.active and not u.share)
        return users
