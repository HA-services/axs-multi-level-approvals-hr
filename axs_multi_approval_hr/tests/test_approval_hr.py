from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


def _groups_field(env):
    return 'group_ids' if 'group_ids' in env['res.users']._fields else 'groups_id'


@tagged('post_install', '-at_install', 'axs_apvhr')
class TestApprovalHr(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env['axs.approval.type'].search([]).write({'active': False})
        Users = env['res.users'].with_context(no_reset_password=True)
        groups = _groups_field(env)
        base = env.ref('base.group_user')

        def user(login, extra=None):
            return Users.create({'name': login.title(), 'login': login, 'email': '%s@example.com' % login,
                                 'company_id': env.company.id, 'company_ids': [(6, 0, env.company.ids)],
                                 groups: [(6, 0, (base | (extra or base)).ids)]})

        cls.u_emp = user('hr_emp')
        cls.u_mgr = user('hr_mgr')
        cls.u_dir = user('hr_dir')
        cls.u_ceo = user('hr_ceo')
        cls.u_head = user('hr_head')
        cls.u_hr = user('hr_officer', env.ref('hr.group_hr_user'))
        cls.u_fallback = user('hr_fallback')
        cls.u_peer = user('hr_peer')
        Employee = env['hr.employee'].sudo()
        cls.e_ceo = Employee.create({'name': 'CEO', 'user_id': cls.u_ceo.id})
        cls.e_dir = Employee.create({'name': 'Director', 'user_id': cls.u_dir.id, 'parent_id': cls.e_ceo.id})
        cls.e_mgr = Employee.create({'name': 'Manager', 'user_id': cls.u_mgr.id, 'parent_id': cls.e_dir.id})
        cls.e_head = Employee.create({'name': 'Head', 'user_id': cls.u_head.id})
        Department = env['hr.department'].sudo()
        cls.d_parent = Department.create({'name': 'HRX Operations', 'manager_id': cls.e_head.id})
        cls.d_team = Department.create({'name': 'HRX Support', 'manager_id': cls.e_dir.id,
                                        'parent_id': cls.d_parent.id})
        cls.job = env['hr.job'].sudo().create({'name': 'HRX Payroll Officer'})
        cls.e_emp = Employee.create({'name': 'Employee', 'user_id': cls.u_emp.id, 'parent_id': cls.e_mgr.id,
                                     'department_id': cls.d_team.id})
        cls.e_peer = Employee.create({'name': 'Peer', 'user_id': cls.u_peer.id, 'job_id': cls.job.id})
        cls.e_orphan = Employee.create({'name': 'Orphan'})

    def _type(self, levels, **values):
        data = {'name': 'HR Test', 'target': 'request', 'fallback_user_id': False,
                'level_ids': [(0, 0, dict({'sequence': (i + 1) * 10, 'name': 'L%s' % (i + 1)}, **lv))
                              for i, lv in enumerate(levels)]}
        data.update(values)
        return self.env['axs.approval.type'].create(data)

    def _request(self, approval_type, user=None, **values):
        user = user or self.u_emp
        return self.env['axs.approval.request'].with_user(user).create(
            dict({'type_id': approval_type.id, 'title': 'Test'}, **values))

    def _waiting(self, request):
        return request.sudo().line_ids.filtered(lambda l: l.state == 'waiting').mapped('user_id')

    # ---------------------------------------------------------------- employee and approvers
    def test_default_employee_and_department(self):
        request = self._request(self._type([{'approver_kind': 'manager'}]))
        self.assertEqual(request.employee_id, self.e_emp)
        self.assertEqual(request.department_id, self.d_team)

    def test_hierarchy_kinds(self):
        cases = [
            ({'approver_kind': 'manager'}, self.u_mgr),
            ({'approver_kind': 'manager_2'}, self.u_dir),
            ({'approver_kind': 'manager_chain', 'chain_depth': 3}, self.u_mgr | self.u_dir | self.u_ceo),
            ({'approver_kind': 'department_manager'}, self.u_dir),
            ({'approver_kind': 'upper_department'}, self.u_head),
            ({'approver_kind': 'department_of', 'department_id': self.d_parent.id}, self.u_head),
            ({'approver_kind': 'job', 'job_id': self.job.id}, self.u_peer),
        ]
        for level, expected in cases:
            approval_type = self._type([level])
            request = self._request(approval_type)
            self.assertEqual(approval_type.level_ids._axs_approvers(request.sudo()), expected, level)
            approval_type.active = False

    def test_chain_stops_at_top_and_loops(self):
        self.e_ceo.parent_id = self.e_emp
        approval_type = self._type([{'approver_kind': 'manager_chain', 'chain_depth': 10}])
        request = self._request(approval_type)
        users = approval_type.level_ids._axs_approvers(request.sudo())
        self.assertEqual(users, self.u_mgr | self.u_dir | self.u_ceo)

    def test_level_fallback_users(self):
        approval_type = self._type([{'approver_kind': 'manager', 'user_ids': [(6, 0, self.u_fallback.ids)]}])
        self.assertTrue(approval_type.level_ids.uses_fallback)
        request = self._request(approval_type, user=self.u_hr, employee_id=self.e_orphan.id)
        request.with_user(self.u_hr).action_submit()
        self.assertEqual(self._waiting(request), self.u_fallback)

    def test_no_approver_raises(self):
        approval_type = self._type([{'approver_kind': 'manager'}])
        request = self._request(approval_type, user=self.u_hr, employee_id=self.e_orphan.id)
        with self.assertRaises(UserError):
            request.with_user(self.u_hr).action_submit()

    def test_constraints(self):
        with self.assertRaises(ValidationError):
            self._type([{'approver_kind': 'department_of'}])
        with self.assertRaises(ValidationError):
            self._type([{'approver_kind': 'job'}])

    # ---------------------------------------------------------------- requests for other employees
    def test_only_hr_can_choose_employee(self):
        approval_type = self._type([{'approver_kind': 'manager'}])
        with self.assertRaises(AccessError):
            self._request(approval_type, employee_id=self.e_peer.id)
        Request = self.env['axs.approval.request']
        self.assertTrue(Request.with_user(self.u_hr).default_get(['can_choose_employee'])['can_choose_employee'])
        self.assertFalse(Request.with_user(self.u_emp).default_get(['can_choose_employee'])['can_choose_employee'])
        request = self._request(approval_type, user=self.u_hr, employee_id=self.e_emp.id)
        request.with_user(self.u_hr).action_submit()
        self.assertEqual(self._waiting(request), self.u_mgr)

    def test_document_employee(self):
        # a document with an Employee field (users have one): its employee is used, whoever asks
        approval_type = self._type([{'approver_kind': 'manager'}])
        Request = self.env['axs.approval.request'].with_user(self.u_dir)
        values = Request._axs_document_values(approval_type, self.u_emp)
        self.assertEqual(values['employee_id'], self.e_emp.id)
        request = Request.create(values)
        self.assertEqual(request.employee_id, self.e_emp)
        self.assertEqual(approval_type.level_ids._axs_approvers(request.sudo()), self.u_mgr)

    # ---------------------------------------------------------------- flow
    def test_full_flow_with_skip_repeated(self):
        # the director is manager's manager and department manager: asked once
        approval_type = self._type([{'approver_kind': 'manager'}, {'approver_kind': 'manager_2'},
                                    {'approver_kind': 'department_manager'}, {'approver_kind': 'upper_department'}],
                                   skip_repeated=True)
        request = self._request(approval_type)
        request.with_user(self.u_emp).action_submit()
        self.assertEqual(self._waiting(request), self.u_mgr)
        request.with_user(self.u_mgr).action_approve()
        self.assertEqual(self._waiting(request), self.u_dir)
        request.with_user(self.u_dir).action_approve()
        self.assertEqual(self._waiting(request), self.u_head)
        skipped = request.sudo().line_ids.filtered(lambda l: l.level_name == 'L3')
        self.assertEqual(skipped.state, 'approved')
        self.assertFalse(skipped.activity_id)
        request.with_user(self.u_head).action_approve()
        self.assertEqual(request.state, 'approved')

    def test_without_skip_repeated(self):
        approval_type = self._type([{'approver_kind': 'manager_2'}, {'approver_kind': 'department_manager'}])
        request = self._request(approval_type)
        request.with_user(self.u_emp).action_submit()
        request.with_user(self.u_dir).action_approve()
        self.assertEqual(request.state, 'pending')
        self.assertEqual(self._waiting(request), self.u_dir)
        request.with_user(self.u_dir).action_approve()
        self.assertEqual(request.state, 'approved')

    def test_skip_repeated_last_level_approves(self):
        approval_type = self._type([{'approver_kind': 'manager_2'}, {'approver_kind': 'department_manager'}],
                                   skip_repeated=True)
        request = self._request(approval_type)
        request.with_user(self.u_emp).action_submit()
        request.with_user(self.u_dir).action_approve()
        self.assertEqual(request.state, 'approved')

    # ---------------------------------------------------------------- path, visibility, templates
    def test_path_preview(self):
        approval_type = self._type([{'approver_kind': 'manager'}, {'approver_kind': 'job', 'job_id': self.job.id}])
        request = self._request(approval_type)
        html = str(request.path_html)
        self.assertIn('Hr_Mgr', html)
        self.assertIn('Hr_Peer', html)
        orphan = self._request(approval_type, user=self.u_hr, employee_id=self.e_orphan.id)
        self.assertIn('No approver found', str(orphan.path_html))
        request.with_user(self.u_emp).action_submit()
        request.invalidate_recordset()
        self.assertFalse(request.path_html)

    def test_team_visibility(self):
        approval_type = self._type([{'approver_kind': 'manager'}])
        request = self._request(approval_type)
        Request = self.env['axs.approval.request']
        self.assertIn(request, Request.with_user(self.u_dir).search([]))  # department manager
        self.assertIn(request, Request.with_user(self.u_mgr).search([]))  # line manager
        self.assertIn(request, Request.with_user(self.u_hr).search([]))  # employees officer
        self.assertNotIn(request, Request.with_user(self.u_peer).search([]))
        with self.assertRaises(AccessError):
            request.with_user(self.u_dir).write({'name': 'Changed'})

    def test_employee_smart_button(self):
        approval_type = self._type([{'approver_kind': 'manager'}])
        self._request(approval_type)
        self._request(approval_type)
        employee = self.e_emp.with_user(self.u_hr)
        self.assertEqual(employee.axs_approval_count, 2)
        action = employee.action_axs_approval_requests()
        self.assertEqual(action['domain'], [('employee_id', '=', self.e_emp.id)])

    def test_hr_templates(self):
        admin = self.env.ref('base.user_admin')
        templates = self.env['axs.approval.hr.template'].search([])
        self.assertEqual(len(templates), 9)
        wizard = self.env['axs.approval.hr.template.wizard'].with_user(admin).create({
            'template_ids': [(6, 0, templates.ids)], 'fallback_user_id': self.u_fallback.id})
        action = wizard.action_create()
        types = self.env['axs.approval.type'].browse(action['domain'][0][2])
        self.assertEqual(len(types), 9)
        loan = types.filtered(lambda t: t.name == 'Employee Loan')
        self.assertEqual(loan.level_ids.mapped('approver_kind'), ['manager', 'department_manager', 'group'])
        self.assertTrue(loan.skip_repeated)
        request = self._request(loan, amount=500, date_from='2026-01-01', date_to='2026-06-30')
        request.with_user(self.u_emp).action_submit()
        self.assertEqual(self._waiting(request), self.u_mgr)
        request.with_user(self.u_mgr).action_approve()
        request.with_user(self.u_dir).action_approve()
        self.assertIn(self.u_hr, self._waiting(request))
        request.with_user(self.u_hr).action_approve()
        self.assertEqual(request.state, 'approved')
