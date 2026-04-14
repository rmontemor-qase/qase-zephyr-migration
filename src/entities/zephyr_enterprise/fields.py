import asyncio
import json

from qaseio.models import CustomFieldCreateValueInner

from ...service import QaseService, ZephyrEnterpriseService
from ...support import Logger, Mappings, ConfigManager as Config, Pools


class Fields:
    def __init__(
            self, 
            qase_service: QaseService,
            source_service: ZephyrEnterpriseService,
            logger: Logger,
            mappings: Mappings,
            config: Config,
            pools: Pools,
    ):
        self.qase = qase_service
        self.zephyr = source_service
        self.logger = logger
        self.mappings = mappings
        self.config = config
        self.pools = pools

        self.refs_id = None
        self.system_fields = []

        self.map = {}
        self.logger.divider()

    def import_fields(self):
        return asyncio.run(self.import_fields_async())
    
    async def import_fields_async(self):
        self.logger.log('[Fields] Loading custom fields from Qase')
        qase_custom_fields = await self.pools.qs(self.qase.get_case_custom_fields)
        qase_custom_fields = qase_custom_fields or []

        self.logger.log('[Fields] Loading custom fields from Zephyr Enterprise')
        zephyr_custom_fields = await self.pools.source(self.zephyr.get_case_custom_fields)

        self.logger.log('[Fields] Loading system fields from Qase')
        qase_system_fields = await self.pools.qs(self.qase.get_system_fields)
        qase_system_fields = qase_system_fields or []
        for field in qase_system_fields:
            self.system_fields.append(field.to_dict())
        self.mappings.register_qase_system_fields(self.system_fields)

        #async with asyncio.TaskGroup() as tg:
        #    tg.create_task(self._create_types_map())
        #    tg.create_task(self._create_priorities_map())

        total = len(zephyr_custom_fields)
        
        self.logger.log(f'[Fields] Found {str(total)} custom fields')

        fields_to_import = self._get_fields_to_import(zephyr_custom_fields)

        i = 0
        self.logger.print_status('Importing custom fields', i, total)
        self.mappings.stats.add_custom_field('zephyr-enterprise', total)
        async with asyncio.TaskGroup() as tg:
            for field in zephyr_custom_fields:
                i += 1
                if field['name'] in fields_to_import and field['isVisible']:
                    if field['type_id'] in self.mappings.zephyr_enterprise_fields_type:
                        tg.create_task(self._create_custom_field(field, qase_custom_fields))
                else:
                    self.logger.log(f'[Fields] Skipping custom field: {field["name"]}')
                self.logger.print_status('Importing custom fields', i, total)

        return self.mappings

    def _get_fields_to_import(self, custom_fields):
        self.logger.log('[Fields] Building a map for fields to import')
        fields_to_import = self.config.get('tests.fields')
        if fields_to_import is not None and len(fields_to_import) == 0 and not fields_to_import:
            for field in custom_fields:
                fields_to_import.append(field['name'])
        return fields_to_import

    async def _create_custom_field(self, field, qase_fields):
        # Skip if field already exists
        if qase_fields and len(qase_fields) > 0:
            for qase_field in qase_fields:
                if qase_field.title == field['displayName'] and self.mappings.zephyr_enterprise_fields_type[field['fieldTypeMetadata']] == self.mappings.qase_fields_type[qase_field.type.lower()]:
                    self.logger.log('[Fields] Custom field already exists: ' + field['displayName'])
                    if qase_field.type.lower() in ("selectbox", "multiselect", "radio"):
                        field['qase_values'] = {}
                        values = json.loads(qase_field.value)
                        for value in values:
                            field['qase_values'][value['id']] = value['title']
                    field['qase_id'] = qase_field.id
                    self.mappings.custom_fields[field['displayName']] = field
                    return

        data = self._prepare_custom_field_data(field, self.mappings)
        qase_id = await self.pools.qs(self.qase.create_custom_field, data)
        if qase_id > 0:
            self.logger.log('[Fields] Custom field created: ' + field['label'])
            field['qase_id'] = qase_id
            self.mappings.custom_fields[field['fieldName']] = field
            self.mappings.stats.add_custom_field('qase')

    def _prepare_custom_field_data(self, field, mappings) -> dict:
        data = {
            'title': field['displayName'],
            'entity': 0,  # 0 - case, 1 - run, 2 - defect,
            'type': self.mappings.zephyr_enterprise_fields_type[field['fieldTypeMetadata']],
            'value': [],
            'is_filterable': True,
            'is_visible': field['isVisible'],
            'is_required': field['mandatory'],
        }

        if not field['allProject']:
            data['is_enabled_for_all_projects'] = True
        else:
            data['is_enabled_for_all_projects'] = False

        if self.__get_default_value(field):
            data['default_value'] = self.__get_default_value(field)
        if field['type_id'] == 12 or field['type_id'] == 6:
            if len(field['configs']) > 0:
                values = self.__split_values(field['configs'][0]['options']['items'])
                field['qase_values'] = {}
                for key, value in values.items():
                    data['value'].append(
                        CustomFieldCreateValueInner(
                            id=int(key)+1,  # Zephyr option keys may start at 0
                            title=value,
                        ),
                    )
                    field['qase_values'][int(key)+1] = value
            else:
                self.logger.log('Error creating custom field: ' + field['label'] + '. No options found', 'warning')
        return data