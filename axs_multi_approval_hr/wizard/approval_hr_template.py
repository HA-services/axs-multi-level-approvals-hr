from odoo import _, fields, models
from odoo.exceptions import UserError

# stand-alone HR request types: field modes and levels (approver kinds of Multi-Level Approvals Pro and this module)
HR_TEMPLATES = {
    'salary_advance': {
        'name': 'Salary Advance', 'description': 'An advance on next salary, repaid through payroll.',
        'modes': {'amount_mode': 'required', 'date_mode': 'optional'},
        'levels': [('Line manager', 'manager'), ('Human resources', 'hr')],
    },
    'loan': {
        'name': 'Employee Loan', 'description': 'A loan repaid over a period. Attach the signed agreement.',
        'modes': {'amount_mode': 'required', 'period_mode': 'required', 'attachment_mode': 'optional'},
        'levels': [('Line manager', 'manager'), ('Department manager', 'department_manager'), ('Human resources', 'hr')],
    },
    'overtime': {
        'name': 'Overtime', 'description': 'Hours worked beyond the schedule, for a given day.',
        'modes': {'date_mode': 'required', 'quantity_mode': 'required'},
        'levels': [('Line manager', 'manager')],
    },
    'business_trip': {
        'name': 'Business Trip', 'description': 'Travel for customers, partners, events or other sites.',
        'modes': {'period_mode': 'required', 'amount_mode': 'optional', 'partner_mode': 'optional'},
        'levels': [('Line manager', 'manager'), ('Human resources', 'hr')],
    },
    'training': {
        'name': 'Training', 'description': 'Courses, certifications and conferences.',
        'modes': {'period_mode': 'required', 'amount_mode': 'required', 'partner_mode': 'optional'},
        'levels': [('Line manager', 'manager'), ('Human resources', 'hr')],
    },
    'remote_work': {
        'name': 'Remote Work', 'description': 'Working from home or another place for a period.',
        'modes': {'period_mode': 'required'},
        'levels': [('Line manager', 'manager')],
    },
    'resignation': {
        'name': 'Resignation', 'description': 'Notice of resignation with the last working day.',
        'modes': {'date_mode': 'required', 'attachment_mode': 'optional'},
        'levels': [('Line manager', 'manager'), ('Department manager', 'department_manager'), ('Human resources', 'hr')],
    },
    'certificate': {
        'name': 'Employment Certificate', 'description': 'Salary certificate, experience letter or no objection letter.',
        'modes': {'reference_mode': 'optional', 'attachment_mode': 'none'},
        'levels': [('Human resources', 'hr')],
    },
    'equipment': {
        'name': 'Equipment', 'description': 'Laptops, phones, tools and furniture.',
        'modes': {'amount_mode': 'required', 'quantity_mode': 'required'},
        'levels': [('Line manager', 'manager'), ('Human resources', 'hr')],
    },
}


class AxsApprovalHrTemplateWizard(models.TransientModel):
    _name = 'axs.approval.hr.template.wizard'
    _description = 'Create HR Request Types'

    template_ids = fields.Many2many('axs.approval.hr.template', string='Request Types', required=True)
    hr_user_ids = fields.Many2many(
        'res.users', string='Human Resources Approvers', domain=[('share', '=', False)],
        help='Asked at the Human resources levels. Leave empty to ask the Employees officers.')
    fallback_user_id = fields.Many2one(
        'res.users', string='Fallback Approver', default=lambda self: self.env.user, domain=[('share', '=', False)],
        help='Asked when an employee has no manager or no department manager.')
    skip_repeated = fields.Boolean(string='Skip Repeated Approvers', default=True)

    def action_create(self):
        self.ensure_one()
        if not self.template_ids:
            raise UserError(_('Choose at least one request type.'))
        hr_group = self.env.ref('hr.group_hr_user')
        types = self.env['axs.approval.type']
        for template in self.template_ids:
            data = HR_TEMPLATES[template.code]
            levels = []
            for index, (name, kind) in enumerate(data['levels'], start=1):
                level = {'sequence': index * 10, 'name': name}
                if kind == 'hr':
                    if self.hr_user_ids:
                        level.update(approver_kind='users', user_ids=[(6, 0, self.hr_user_ids.ids)])
                    else:
                        level.update(approver_kind='group', group_id=hr_group.id)
                else:
                    level.update(approver_kind=kind, user_ids=[(6, 0, self.fallback_user_id.ids)])
                levels.append((0, 0, level))
            values = {
                'name': _(data['name']),
                'description': _(data['description']),
                'target': 'request',
                'skip_repeated': self.skip_repeated,
                'fallback_user_id': self.fallback_user_id.id,
                'level_ids': levels,
            }
            values.update(data['modes'])
            types |= self.env['axs.approval.type'].create(values)
        return {
            'type': 'ir.actions.act_window',
            'name': _('HR Request Types'),
            'res_model': 'axs.approval.type',
            'view_mode': 'list,form',
            'domain': [('id', 'in', types.ids)],
        }


class AxsApprovalHrTemplate(models.Model):
    """The HR request templates, as records so they can be chosen as tags."""
    _name = 'axs.approval.hr.template'
    _description = 'HR Request Template'
    _order = 'sequence, id'

    code = fields.Selection([(key, data['name']) for key, data in HR_TEMPLATES.items()], required=True)
    name = fields.Char(required=True, translate=True)
    description = fields.Char(translate=True)
    sequence = fields.Integer(default=10)

    _code_unique = models.Constraint(
        'UNIQUE(code)',
        'One template per code.',
    )

