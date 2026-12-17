# -*- coding: utf-8 -*-

from imio.helpers.content import disable_link_integrity_checks
from imio.helpers.setup import load_type_from_package
from Products.PloneMeeting.migrations import logger
from Products.PloneMeeting.migrations import Migrator
from Products.PloneMeeting.migrations.migrate_to_4217 import Migrate_To_4217
from Products.PloneMeeting.migrations.migrate_to_4217_1 import Migrate_To_4217_1
from Products.PloneMeeting.migrations.migrate_to_4217_2 import Migrate_To_4217_2
from Products.PloneMeeting.migrations.migrate_to_4217_3 import Migrate_To_4217_3
from Products.PloneMeeting.migrations.migrate_to_4217_4 import Migrate_To_4217_4
from Products.PloneMeeting.migrations.migrate_to_4217_5 import Migrate_To_4217_5
from Products.PloneMeeting.migrations.migrate_to_4218 import Migrate_To_4218


class Migrate_To_4218_1(Migrator):

    def _upgradeStartedFrom4218(self):
        """GenericSetup and imio.migrator store the profile version once every
           upgrade step ran, so while this step runs it is still the version
           the upgrade started from."""
        return self.ps.getLastVersionForProfile(self.profile_name) == ('4218', )

    def _runStepsAddedAfterFirst4218(self):
        """Sites migrated with the first version of the upgrade step to 4218
           (4217 -> 4218) did not run upgrade steps 4217.1 to 4217.5 and
           the CKeditor configuration of 4218 added after.
           4217 is run again as it is cheap and the 4216 -> 4217 step was
           wrongly registered with the 4216 handler for a while."""
        logger.info('Running upgrade steps added after the first version of the upgrade step to 4218...')
        Migrate_To_4217(self.portal).run()
        Migrate_To_4217_1(self.portal).run()
        Migrate_To_4217_2(self.portal).run()
        Migrate_To_4217_3(self.portal).run()
        Migrate_To_4217_4(self.portal).run()
        Migrate_To_4217_5(self.portal).run()
        Migrate_To_4218(self.portal)._configureExtraAllowedContentForCKeditor()
        logger.info('Done.')

    def _disableLinkIntegrityChecks(self):
        """Disable link integrity checks globally.
           Migrator disables it while migrating and restores the original value
           in Migrator.finish, so the original value is changed to keep it disabled."""
        logger.info('Disabling link integrity checks...')
        disable_link_integrity_checks()
        self.original_link_integrity = False
        logger.info('Done.')

    def _removeUsedPodTemplateIdField(self):
        '''The "used_pod_template_id" field was removed from the annex and annexDecision
           models, the POD template an annex is generated from is stored in "conv_from_uid".
           Existing annexes keep their "used_pod_template_id" attribute, still managed,
           see utils.is_generated_annex.'''
        logger.info('Removing field "used_pod_template_id" from annex and annexDecision...')
        load_type_from_package('annex', 'Products.PloneMeeting:default')
        load_type_from_package('annexDecision', 'Products.PloneMeeting:default')
        logger.info('Done.')

    def run(self, extra_omitted=[], from_migration_to_4200=False):

        logger.info('Migrating to PloneMeeting 4218.1...')
        # a site upgraded from a version lower than 4218 just ran these steps
        if self._upgradeStartedFrom4218():
            self._runStepsAddedAfterFirst4218()
        self._disableLinkIntegrityChecks()
        self._removeUsedPodTemplateIdField()
        logger.info('Migrating to PloneMeeting 4218.1... Done.')


def migrate(context):
    '''This migration function will:

       1) If the upgrade started from 4218, run upgrade steps 4217 to 4217.5 and
          configure CKeditor "extraAllowedContent" to accept "tal:" attributes,
          added after the first version of the upgrade step to 4218;
       2) Disable link integrity checks globally;
       3) Remove field "used_pod_template_id" from the annex and annexDecision types.
    '''
    migrator = Migrate_To_4218_1(context)
    migrator.run()
    migrator.finish()
