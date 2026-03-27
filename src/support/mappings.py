from .stats import Stats


class Mappings:
    def __init__(self, source: str, default_user: int = 1):
        self.suites = {}
        self.users = {}
        self.types = {}
        self.priorities = {}
        self.result_statuses = {}
        self.case_statuses = {}
        self.custom_fields = {}
        self.milestones = {}
        self.configurations = {}
        self.projects = []
        self.attachments_map = {}
        self.shared_steps = {}

        # Zephyr Enterprise project ids -> Qase project codes
        self.project_map = {}
        # Step fields: used to tell step-shaped custom fields from plain case fields
        self.step_fields = []

        self.refs_id = None
        self.group_id = None

        self.zephyr_enterprise_fields_type = {
            1: 2,
            2: 2,
            3: 3,
            4: 4,
            5: 9,
            6: 0,
            7: 0,
            8: 1,
            10: 0,
        }

        self.qase_fields_type = {
            "number": 0,
            "string": 1,
            "text": 2,
            "selectbox": 3,
            "checkbox": 4,
            "radio": 5,
            "multiselect": 6,
            "url": 7,
            "user": 8,
            "datetime": 9,
        }

        self.default_user = default_user
        self.stats = Stats(source=source)


    def get_user_id(self, id: int) -> int:
        if (id in self.users):
            return self.users[id]
        return self.default_user  