{
    'name': 'Multi-Level Approvals Pro: HR | Manager Chains, Team Approvals, HR Request Templates',
    'version': '19.0.1.0.0',
    'summary': 'HR extension of Multi-Level Approvals Pro: approvals by line manager, coach, department and manager '
               'chain with fallback users, requests for employees, team view, HR request templates and analysis.',
    'description': 'Employee-based approvers with fallback users, manager of manager and manager chains, upper '
                   'department, department and job position approvers, requests made for an employee, approval path '
                   'preview, repeated approver skip, team requests, analysis and nine HR request templates.',
    'category': 'Human Resources',
    'author': 'AXSync',
    'website': 'https://axsync.com',
    'support': 'hunain@axsync.com',
    'license': 'OPL-1',
    'price': 25.0,
    'currency': 'USD',
    'depends': ['axs_multi_approval', 'hr'],
    'data': [
        'security/approval_hr_security.xml',
        'security/ir.model.access.csv',
        'data/hr_templates.xml',
        'views/approval_hr_views.xml',
        'wizard/approval_hr_template_views.xml',
        'views/approval_hr_menus.xml',
    ],
    'images': ['static/description/banner.png'],
    'installable': True,
    'auto_install': False,
}
