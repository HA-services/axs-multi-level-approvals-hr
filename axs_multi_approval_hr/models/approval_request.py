from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class AxsApprovalRequest(models.Model):
    _inherit = 'axs.approval.request'

    employee_id = fields.Many2one(
        'hr.employee', string='Employee', tracking=True, index=True,
        default=lambda self: self._axs_default_employee(),
        help='Employee the request is for. Managers, coaches and departments are taken from this employee.')
    department_id = fields.Many2one(related='employee_id.department_id', store=True, string='Department')
    path_html = fields.Html(string='Approval Path', compute='_compute_path_html', sanitize=False)
    can_choose_employee = fields.Boolean(compute='_compute_can_choose_employee',
                                         default=lambda self: self._axs_can_choose_employee())

    @api.model
    def _axs_default_employee(self, user=None):
        user = user or self.env.user
        return self.env['hr.employee'].sudo().search(
            [('user_id', '=', user.id), '|', ('company_id', '=', False), ('company_id', 'in', self.env.companies.ids)],
            limit=1).id

    def _axs_hr_employee(self):
        """Employee of the request, or the requester's employee."""
        self.ensure_one()
        if self.employee_id:
            return self.employee_id
        return self.env['hr.employee'].sudo().browse(self._axs_default_employee(self.user_id))

    @api.depends('state')
    @api.depends_context('uid')
    def _compute_can_choose_employee(self):
        allowed = self._axs_can_choose_employee()
        for rec in self:
            rec.can_choose_employee = allowed

    def _axs_can_choose_employee(self):
        user = self.env.user
        return user.has_group('hr.group_hr_user') or user.has_group('axs_multi_approval.group_approval_manager')

    def _axs_check_employee(self, vals_list):
        if self.env.su or self._axs_can_choose_employee():
            return
        own = set(self.env['hr.employee'].sudo().search([('user_id', '=', self.env.uid)]).ids)
        for vals in vals_list:
            if vals.get('res_model'):
                continue  # requests of documents take the employee of the document
            employee = vals.get('employee_id')
            if employee and employee not in own:
                raise AccessError(_('Only HR officers and approval administrators can make requests for other '
                                    'employees.'))

    @api.model_create_multi
    def create(self, vals_list):
        self._axs_check_employee(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        if 'employee_id' in vals:
            self._axs_check_employee([vals])
            if any(rec.state != 'draft' for rec in self) and not self.env.context.get('axs_approval_flow') \
                    and not self.env.su:
                raise UserError(_('Only draft requests can be changed.'))
        return super().write(vals)

    @api.model
    def _axs_document_values(self, approval_type, record):
        values = super()._axs_document_values(approval_type, record)
        field = record._fields.get('employee_id')
        if field is not None and field.type == 'many2one' and field.comodel_name == 'hr.employee':
            employee = record.sudo().employee_id
            if employee:
                values['employee_id'] = employee.id
        return values

    # ---------------------------------------------------------------- approval path
    @api.depends('type_id', 'amount', 'employee_id', 'user_id', 'state')
    @api.depends_context('uid')
    def _compute_path_html(self):
        delegates = {}
        for rec in self:
            rec.path_html = rec._axs_path_html(delegates) if rec.state == 'draft' and rec.type_id else False

    def _axs_path_html(self, delegates=None):
        """Who will be asked at each level if the request is submitted now (drafts only)."""
        self.ensure_one()
        delegates = {} if delegates is None else delegates
        request = self.sudo()
        approval_type = request.type_id
        rows = []
        Delegation = self.env['axs.approval.delegation'].sudo()
        for _sequence, levels in request._axs_levels():
            for level in levels:
                try:
                    users = level._axs_approvers(request)
                except Exception:  # noqa: BLE001  a document removed or a field missing: shown as unknown
                    users = self.env['res.users']
                if not approval_type.requester_can_approve:
                    users -= request.user_id
                if not users and approval_type.fallback_user_id:
                    users = approval_type.fallback_user_id
                names = []
                for user in users:
                    key = (user.id, approval_type.id)
                    if key not in delegates:
                        delegates[key] = Delegation._axs_delegate(user, approval_type)
                    delegate = delegates[key]
                    names.append(_('%(delegate)s for %(user)s', delegate=delegate.name, user=user.name)
                                 if delegate else user.name)
                rule = dict(level._fields['rule'].selection).get(level.rule)
                if level.rule == 'min':
                    rule = _('%s of them') % min(level.min_count, len(names) or level.min_count)
                cell = escape(', '.join(names)) if names else Markup(
                    '<span class="text-danger">%s</span>') % _('No approver found')
                rows.append(Markup('<tr><td>%s</td><td>%s</td><td>%s</td></tr>') % (level.name, cell, rule))
        if not rows:
            return Markup('<p class="text-muted mb-0">%s</p>') % _('No level applies: the request will be approved '
                                                                   'when submitted.')
        head = Markup('<thead><tr><th>%s</th><th>%s</th><th>%s</th></tr></thead>') % (
            _('Level'), _('Approvers'), _('Who Must Approve'))
        return Markup('<table class="table table-sm o_axs_approval_path mb-0">%s<tbody>%s</tbody></table>') % (
            head, Markup('').join(rows))

    # ---------------------------------------------------------------- repeated approvers
    def _axs_already_approved(self, line):
        return line.request_id.line_ids.filtered(
            lambda l: l.state == 'approved' and l.level_sequence < line.level_sequence
            and l.user_id == line.user_id)

    def _axs_start_level(self, after):
        lines = super()._axs_start_level(after)
        request = self.sudo()
        if not lines or not request.type_id.skip_repeated or request.state != 'pending':
            return lines
        repeated = lines.filtered(lambda l: request._axs_already_approved(l))
        if not repeated:
            return lines
        now = fields.Datetime.now()
        for line in repeated:
            earlier = request._axs_already_approved(line)[:1]
            line.write({'state': 'approved', 'date': now,
                        'comment': _('Already approved at the level %s.') % earlier.level_name})
        repeated._axs_close_activities()
        current = request.line_ids.filtered(lambda l: l.level_sequence == lines[:1].level_sequence)
        if request._axs_level_done(current):
            rest = current.filtered(lambda l: l.state == 'waiting')
            rest.write({'state': 'cancel'})
            rest._axs_close_activities()
            return request._axs_start_level(after=lines[:1].level_sequence)
        return lines


class AxsApprovalRequestLine(models.Model):
    _inherit = 'axs.approval.request.line'

    def _axs_notify(self):
        """Approvers who already approved an earlier level are not asked again when the type skips them."""
        ask = self.filtered(lambda l: not (l.request_id.type_id.sudo().skip_repeated
                                           and l.request_id._axs_already_approved(l)))
        return super(AxsApprovalRequestLine, ask)._axs_notify()
