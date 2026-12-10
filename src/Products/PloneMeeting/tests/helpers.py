# -*- coding: utf-8 -*-

from collective.contact.plonegroup.utils import select_organization
from copy import deepcopy
from ftw.labels.interfaces import ILabelJar
from imio.helpers.content import richtextval
from plone import api
from plone.app.testing import logout
from plone.dexterity.utils import createContentInContainer
from Products.Archetypes.event import ObjectEditedEvent
from Products.CMFCore.permissions import ModifyPortalContent
from Products.CMFCore.permissions import View
from Products.PloneMeeting.profiles import MeetingConfigDescriptor
from Products.PloneMeeting.utils import cleanMemoize
from zope.component import getAdapter
from zope.event import notify


class PloneMeetingTestingHelpers(object):
    '''Stub class that provides some helper methods about testing.'''

    TRANSITIONS_FOR_PROPOSING_ITEM_FIRST_LEVEL_1 = TRANSITIONS_FOR_PROPOSING_ITEM_FIRST_LEVEL_2 = ('propose', )
    TRANSITIONS_FOR_PROPOSING_ITEM_1 = TRANSITIONS_FOR_PROPOSING_ITEM_2 = ('propose', 'prevalidate', )

    TRANSITIONS_FOR_VALIDATING_ITEM_1 = TRANSITIONS_FOR_VALIDATING_ITEM_2 = ('propose', 'validate', )
    TRANSITIONS_FOR_PREVALIDATING_ITEM_1 = TRANSITIONS_FOR_PREVALIDATING_ITEM_2 = ('propose', 'prevalidate', )
    TRANSITIONS_FOR_PRESENTING_ITEM_1 = TRANSITIONS_FOR_PRESENTING_ITEM_2 = (
        'propose', 'prevalidate', 'validate', 'present', )

    TRANSITIONS_FOR_PUBLISHING_MEETING_1 = TRANSITIONS_FOR_PUBLISHING_MEETING_2 = ('freeze', 'publish', )
    TRANSITIONS_FOR_FREEZING_MEETING_1 = TRANSITIONS_FOR_FREEZING_MEETING_2 = ('freeze', )
    TRANSITIONS_FOR_DECIDING_MEETING_1 = TRANSITIONS_FOR_DECIDING_MEETING_2 = ('freeze', 'publish', 'decide')
    TRANSITIONS_FOR_CLOSING_MEETING_1 = TRANSITIONS_FOR_CLOSING_MEETING_2 = ('freeze',
                                                                             'publish',
                                                                             'decide',
                                                                             'close', )
    TRANSITIONS_FOR_ACCEPTING_ITEMS_MEETING_1 = ('freeze', 'publish', 'decide')
    TRANSITIONS_FOR_ACCEPTING_ITEMS_MEETING_2 = ('freeze', 'publish', 'decide')
    BACK_TO_WF_PATH_1 = BACK_TO_WF_PATH_2 = {
        # Meeting
        'created': ('backToDecisionsPublished',
                    'backToDecided',
                    'backToPublished',
                    'backToFrozen',
                    'backToCreated',),
        # MeetingItem
        'itemcreated': ('backToItemPublished',
                        'backToItemFrozen',
                        'backToPresented',
                        'backToValidated',
                        'backToPrevalidated',
                        'backToProposed',
                        'backToItemCreated', ),
        'proposed': ('backToItemPublished',
                     'backToItemFrozen',
                     'backToPresented',
                     'backToValidated',
                     'backToPrevalidated',
                     'backToProposed', ),
        'prevalidated': ('backToItemPublished',
                         'backToItemFrozen',
                         'backToPresented',
                         'backToValidated',
                         'backToPrevalidated', ),
        'validated': ('backToItemPublished',
                      'backToItemFrozen',
                      'backToPresented',
                      'backToValidated', ),
        'presented': ('backToItemPublished',
                      'backToItemFrozen',
                      'backToItemPublished',
                      'backToPresented', )}

    WF_ITEM_STATE_NAME_MAPPINGS_1 = {'itemcreated': 'itemcreated',
                                     'proposed_first_level': 'proposed',
                                     'proposed': 'proposed',
                                     'prevalidated': 'prevalidated',
                                     'validated': 'validated',
                                     'presented': 'presented',
                                     'itemfrozen': 'itemfrozen'}
    WF_ITEM_STATE_NAME_MAPPINGS_2 = {'itemcreated': 'itemcreated',
                                     'proposed_first_level': 'proposed',
                                     'proposed': 'proposed',
                                     'prevalidated': 'prevalidated',
                                     'validated': 'validated',
                                     'presented': 'presented',
                                     'itemfrozen': 'itemfrozen'}
    WF_MEETING_STATE_NAME_MAPPINGS_1 = {'frozen': 'frozen'}
    WF_MEETING_STATE_NAME_MAPPINGS_2 = {'frozen': 'frozen'}

    WF_ITEM_TRANSITION_NAME_MAPPINGS_1 = {
        'backToItemCreated': 'backToItemCreated',
        'backToProposed': 'backToProposed', }
    WF_ITEM_TRANSITION_NAME_MAPPINGS_2 = {
        'backToItemCreated': 'backToItemCreated',
        'backToProposed': 'backToProposed', }
    WF_MEETING_TRANSITION_NAME_MAPPINGS_1 = {}
    WF_MEETING_TRANSITION_NAME_MAPPINGS_2 = {}

    # in which state an item must be after a particular meeting transition?
    ITEM_WF_STATE_AFTER_MEETING_TRANSITION = {'publish_decisions': 'accepted',
                                              'close': 'accepted', }

    def _stateMappingFor(self, state_name, meta_type='MeetingItem'):
        """ """
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        pattern = ''
        if meta_type == 'MeetingItem':
            pattern = 'WF_ITEM_STATE_NAME_MAPPINGS_%d'
        else:
            pattern = 'WF_MEETING_STATE_NAME_MAPPINGS_%d'
        return getattr(self, (pattern % meetingConfigNumber)).get(state_name, state_name)

    def _transitionMappingFor(self, transition_name, meta_type='MeetingItem'):
        """ """
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        pattern = ''
        if meta_type == 'MeetingItem':
            pattern = 'WF_ITEM_TRANSITION_NAME_MAPPINGS_%d'
        else:
            pattern = 'WF_MEETING_TRANSITION_NAME_MAPPINGS_%d'
        return getattr(self, (pattern % meetingConfigNumber)).get(transition_name, transition_name)

    def _createMeetingWithItems(self, meetingDate=None):
        '''Create a meeting with a bunch of items.'''
        def _set_proposing_group(item, org):
            """Take into account fact that configuration uses groupsInCharge."""
            groups_in_charge = org.groups_in_charge
            if groups_in_charge:
                item.setProposingGroupWithGroupInCharge(
                    '{0}__groupincharge__{1}'.format(
                        org.UID(), groups_in_charge[0]))
            else:
                item.setProposingGroup(org.UID())
        meeting = self.create('Meeting', date=meetingDate)
        # a meeting could be created with items if it has
        # recurring items...  But we can also add some more...
        # id=item-1
        item1 = self.create('MeetingItem', title='Item 1')
        _set_proposing_group(item1, self.vendors)
        item1.setAssociatedGroups((self.developers_uid,))
        item1.setPrivacy('public')
        item1.setPollType('secret_separated')
        item1.setCategory('research')
        item1.setClassifier('classifier3')
        item1.reindexObject()
        # id=item-2
        item2 = self.create('MeetingItem', title='Item 2')
        _set_proposing_group(item2, self.developers)
        item2.setPrivacy('public')
        item2.setPollType('no_vote')
        item2.setCategory('development')
        item2.setClassifier('classifier2')
        item2.reindexObject()
        # id=item-3
        item3 = self.create('MeetingItem', title='Item 3')
        _set_proposing_group(item3, self.vendors)
        item3.setPrivacy('secret')
        item3.setPollType('freehand')
        item3.setCategory('development')
        item3.setClassifier('classifier2')
        item3.reindexObject()
        # id=item-4
        item4 = self.create('MeetingItem', title='Item 4')
        _set_proposing_group(item4, self.developers)
        item4.setPrivacy('secret')
        item4.setPollType('freehand')
        item4.setCategory('events')
        item4.setClassifier('classifier1')
        item4.reindexObject()
        # id=item-5
        item5 = self.create('MeetingItem', title='Item 5')
        _set_proposing_group(item5, self.vendors)
        item5.setPrivacy('public')
        item5.setPollType('secret')
        item5.setCategory('events')
        item5.setClassifier('classifier1')
        item5.reindexObject()
        for item in (item1, item2, item3, item4, item5):
            item.setDecision('<p>A decision</p>')
            self.presentItem(item)
        return meeting

    def _getTransitionsToCloseAMeeting(self):
        """ """
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        return getattr(self, ('TRANSITIONS_FOR_CLOSING_MEETING_%d' % meetingConfigNumber))

    def _getNecessaryMeetingTransitionsToAcceptItem(self):
        '''Returns the necessary transitions to trigger on the Meeting before being
           able to accept an item.'''
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        return getattr(self, ('TRANSITIONS_FOR_ACCEPTING_ITEMS_MEETING_%d' % meetingConfigNumber))

    def get_transitions_for_proposing_item(self, first_level=False):
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        if first_level:
            return getattr(
                self, ('TRANSITIONS_FOR_PROPOSING_ITEM_FIRST_LEVEL_%d' % meetingConfigNumber))
        else:
            return getattr(
                self, ('TRANSITIONS_FOR_PROPOSING_ITEM_%d' % meetingConfigNumber))

    def proposeItem(self, item, first_level=False, as_manager=True, clean_memoize=True):
        '''Propose passed p_item using TRANSITIONS_FOR_PROPOSING_ITEM_x.
           The p_meetingConfigNumber specify if we use meetingConfig or meetingConfig2, so
           the _x here above in TRANSITIONS_FOR_PROPOSING_ITEM_x is 1 or 2.
           If p_first_level is True, we will use TRANSITIONS_FOR_PROPOSING_ITEM_FIRST_LEVEL_x,
           this makes it possible to reach an intermediate propose level.'''
        self._doTransitionsFor(item,
                               self.get_transitions_for_proposing_item(first_level),
                               as_manager=as_manager,
                               clean_memoize=clean_memoize)

    def prevalidateItem(self, item, as_manager=True, clean_memoize=True):
        '''Prevalidate passed p_item using TRANSITIONS_FOR_PREVALIDATING_ITEM_x.
           The p_meetingConfigNumber specify if we use meetingConfig or meetingConfig2, so
           the _x here above in TRANSITIONS_FOR_PREVALIDATING_ITEM_x is 1 or 2.'''
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        self._doTransitionsFor(
            item,
            getattr(self, ('TRANSITIONS_FOR_PREVALIDATING_ITEM_%d' % meetingConfigNumber)),
            as_manager=as_manager,
            clean_memoize=clean_memoize)

    def validateItem(self, item, as_manager=True, clean_memoize=True):
        '''Validate passed p_item using TRANSITIONS_FOR_VALIDATING_ITEM_x.
           The p_meetingConfigNumber specify if we use meetingConfig or meetingConfig2, so
           the _x here above in TRANSITIONS_FOR_VALIDATING_ITEM_x is 1 or 2.'''
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        self._doTransitionsFor(
            item,
            getattr(self, ('TRANSITIONS_FOR_VALIDATING_ITEM_%d' % meetingConfigNumber)),
            as_manager=as_manager,
            clean_memoize=clean_memoize)

    def presentItem(self, item, as_manager=True, clean_memoize=True):
        '''Present passed p_item using TRANSITIONS_FOR_PRESENTING_ITEM_x.
           The p_meetingConfigNumber specify if we use meetingConfig or meetingConfig2, so
           the _x here above in TRANSITIONS_FOR_PRESENTING_ITEM_x is 1 or 2.'''
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        self._doTransitionsFor(
            item,
            getattr(self, ('TRANSITIONS_FOR_PRESENTING_ITEM_%d' % meetingConfigNumber)),
            as_manager=as_manager,
            clean_memoize=clean_memoize)

    def publishMeeting(self, meeting, as_manager=False, clean_memoize=True):
        '''Publish passed p_meeting using TRANSITIONS_FOR_PUBLISHING_MEETING_x.
           The p_meetingConfigNumber specify if we use meetingConfig or meetingConfig2, so
           the _x here above in TRANSITIONS_FOR_PUBLISHING_MEETING_x is 1 or 2.'''
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        self._doTransitionsFor(
            meeting,
            getattr(self, ('TRANSITIONS_FOR_PUBLISHING_MEETING_%d' % meetingConfigNumber)),
            as_manager=as_manager,
            clean_memoize=clean_memoize)

    def freezeMeeting(self, meeting, as_manager=False, clean_memoize=True):
        '''Freeze passed p_meeting using TRANSITIONS_FOR_FREEZING_MEETING_x.
           The p_meetingConfigNumber specify if we use meetingConfig or meetingConfig2, so
           the _x here above in TRANSITIONS_FOR_FREEZING_MEETING_x is 1 or 2.'''
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        self._doTransitionsFor(
            meeting,
            getattr(self, ('TRANSITIONS_FOR_FREEZING_MEETING_%d' % meetingConfigNumber)),
            as_manager=as_manager,
            clean_memoize=clean_memoize)

    def decideMeeting(self, meeting, as_manager=False, clean_memoize=True):
        '''Decide passed p_meeting using TRANSITIONS_FOR_DECIDING_MEETING_x.
           The p_meetingConfigNumber specify if we use meetingConfig or meetingConfig2, so
           the _x here above in TRANSITIONS_FOR_DECIDING_MEETING_x is 1 or 2.'''
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        self._doTransitionsFor(
            meeting,
            getattr(self, ('TRANSITIONS_FOR_DECIDING_MEETING_%d' % meetingConfigNumber)),
            as_manager=as_manager,
            clean_memoize=clean_memoize)

    def apply_meeting_transition_to_late_state(self, meeting, as_manager=False, clean_memoize=True):
        self.freezeMeeting(meeting, as_manager, clean_memoize)

    def closeMeeting(self, meeting, as_manager=False, clean_memoize=True):
        '''Close passed p_meeting using TRANSITIONS_FOR_CLOSING_MEETING_x.
           The p_meetingConfigNumber specify if we use meetingConfig or meetingConfig2, so
           the _x here above in TRANSITIONS_FOR_CLOSING_MEETING_x is 1 or 2.'''
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        self._doTransitionsFor(
            meeting,
            getattr(self, ('TRANSITIONS_FOR_CLOSING_MEETING_%d' % meetingConfigNumber)),
            as_manager=as_manager,
            clean_memoize=clean_memoize)

    def backToState(self, itemOrMeeting, state, as_manager=True, comment=""):
        """Set the p_item back to p_state.
           Given p_state MUST BE original state name, aka state existing in PloneMeeting workflow."""
        # if a wf path is defined in BACK_TO_WF_PATH_x to go to relevant state, use it
        # if not, trigger every 'backToXXX' existing transition
        meetingConfigNumber = self._determinateUsedMeetingConfigNumber()
        BACK_TO_WF_PATH = getattr(self, 'BACK_TO_WF_PATH_%d' % meetingConfigNumber)
        useDefinedWfPath = False
        # check if a mapping exist for state name, returns original state if no mapping exists
        state = self._stateMappingFor(state)
        if state in BACK_TO_WF_PATH:
            transitions = BACK_TO_WF_PATH[state]
            useDefinedWfPath = True
        # do things as admin to avoid permission issues
        if as_manager:
            currentUser = self.member.getId()
            self.changeUser('admin')
        max_attempts = 20
        nb_attempts = 0
        while not itemOrMeeting.query_state() == state and nb_attempts <= max_attempts:
            nb_attempts += 1
            if not useDefinedWfPath:
                transitions = self.transitions(itemOrMeeting)
            for tr in transitions:
                if (tr.startswith('back') or useDefinedWfPath) and tr in self.transitions(itemOrMeeting):
                    self.do(itemOrMeeting, tr, comment=comment)
                    break
        if nb_attempts >= max_attempts or itemOrMeeting.query_state() != state:
            raise ValueError('Unable to go back to {}'.format(state))
        if as_manager:
            self.changeUser(currentUser)

    def _doTransitionsFor(self, itemOrMeeting, transitions, as_manager=False, comment="", clean_memoize=True):
        """Helper that just trigger given p_transitions on given p_itemOrMeeting."""
        # do things as admin to avoid permission issues
        self.request['disable_check_required_data'] = True
        if as_manager:
            currentUser = self.member.getId()
            self.changeUser('admin', clean_memoize=clean_memoize)
        for tr in transitions:
            if tr in self.transitions(itemOrMeeting):
                self.do(itemOrMeeting, tr, comment=comment, clean_memoize=clean_memoize)
        if as_manager:
            self.changeUser(currentUser, clean_memoize=clean_memoize)
        self.request['disable_check_required_data'] = False

    def _determinateUsedMeetingConfigNumber(self):
        """Helper method that check if we use meetingConfig or meetingConfig2."""
        if self.meetingConfig.getId() == self.meetingConfig2.getId():
            # we are using meetingConfig2
            return 2
        return 1

    def _removeAllMembers(self, group, members):
        """Allow to remove all members from a group.
           Overrided to do it as 'Manager' to be able not
           to change permissions ever lines"""
        from plone.app.testing.helpers import setRoles
        currentMember = api.user.get_current()
        currentMemberRoles = tuple(currentMember.getRoles())
        setRoles(self.portal, currentMember.getId(), currentMemberRoles + ('Manager', ))
        for member in members:
            group.removeMember(member)
        setRoles(self.portal, currentMember.getId(), currentMemberRoles)

    def _remove_all_members_from_groups(self, group_id_list):
        for group in group_id_list:
            self._removeAllMembers(
                api.group.get(group),
                api.group.get(group).getMemberIds())

    def _addAllMembers(self, group, members):
        """Allow to add again all the members from a group.
           Overrided to do it as 'Manager' to be able not
           to change permissions ever lines"""
        from plone.app.testing.helpers import setRoles
        currentMember = api.user.get_current()
        currentMemberRoles = currentMember.getRoles()
        setRoles(self.portal, currentMember.getId(), currentMemberRoles + ['Manager', ])
        for member in members:
            group.addMember(member)
        setRoles(self.portal, currentMember.getId(), currentMemberRoles)

    def _removeUsersFromEveryGroups(self, user_ids):
        """Remove extra users from their groups to not break test,
           useful for profiles having extra users or roles."""
        for extra_user_id in user_ids:
            user = api.user.get(extra_user_id)
            # remove from every groups, bypass Plone groups (including virtual)
            for group_id in [user_group_id for user_group_id in user.getGroups()
                             if '_' in user_group_id]:
                api.group.remove_user(groupname=group_id, username=extra_user_id)

    def _initial_state(self, obj):
        """Return the workflow initial_state of given p_obj."""
        wf_name = self.wfTool.getWorkflowsFor(obj)[0].getId()
        return self.wfTool[wf_name].initial_state

    def _make_not_found_user(self, user_id='new_test_user'):
        """Add a p_user_id member to the p_group_id group then delete it."""
        currentUser = self.member.getId()
        self.changeUser('admin')
        membershipTool = api.portal.get_tool('portal_membership')
        membershipTool.addMember(id=user_id,
                                 password='12345',
                                 roles=('Member', ),
                                 domains=())
        self._addPrincipalToGroup(user_id, self.developers_creators)
        membershipTool.deleteMembers((user_id, ))
        # now we have a 'not found' user in developers_creators
        self.assertTrue((user_id, '<{0}: not found>'.format(user_id)) in
                        self.portal.acl_users.source_groups.listAssignedPrincipals(
                            self.developers_creators))
        # groupData.getGroupMembers/groupData.getGroupMemberIds ignore not found
        self.assertFalse(user_id in api.group.get(self.developers_creators).getGroupMemberIds())
        self.changeUser(currentUser)

    def _check_access(self, obj, userIds=[], read=True, write=True):
        """ """
        original_user_id = self.member.getId()
        # no userIds means use current user id
        if not userIds:
            userIds = [original_user_id]
        for userId in userIds:
            self.changeUser(userId)
            if read:
                self.assertTrue(self.hasPermission(View, obj),
                                'Should have "View" on obj')
            else:
                self.assertFalse(self.hasPermission(View, obj),
                                 'Should not "View" on obj')
            if write:
                self.assertTrue(self.hasPermission(ModifyPortalContent, obj),
                                'Should have "Modify" on obj')
            else:
                self.assertFalse(self.hasPermission(ModifyPortalContent, obj),
                                 'Should not "Modify" on obj')
        self.changeUser(original_user_id)

    def _setupStorePodAsAnnex(self):
        """ """
        cfg = self.meetingConfig
        pod_template = cfg.podtemplates.itemTemplate
        annex_type = cfg.annexes_types.item_annexes.get('item-annex')
        pod_template.store_as_annex = annex_type.UID()
        self.request.set('template_uid', pod_template.UID())
        self.request.set('output_format', 'odt')
        self.request.set('store_as_annex', '1')
        # create an item
        original_member_id = self.member.getId()
        self.changeUser('pmCreator1')
        item = self.create('MeetingItem')
        if original_member_id:
            self.changeUser(original_member_id)
        return pod_template, annex_type, item

    def _setup_esign(self):
        """Setup for imio.esign tests."""
        cfg = self.meetingConfig
        cfg.setAnnexRestrictShownAndEditableAttributes(('signed_edit', ))
        # setup signers
        person1 = self.portal.contacts.person1
        person1.userid = "pmReviewer1"
        person1.reindexObject(idxs=['userid'])
        held_pos1 = person1.held_pos1
        held_pos1_uid = held_pos1.UID()
        person2 = self.portal.contacts.person2
        person2.userid = "pmReviewer2"
        person2.reindexObject(idxs=['userid'])
        held_pos2 = person2.held_pos2
        held_pos2_uid = held_pos2.UID()
        held_pos1.usages = ['signer']
        held_pos2.usages = ['signer']
        # setup certifiedSignatures
        certified = [
            {'signatureNumber': '1',
             'name': '',
             'function': 'Function1',
             'held_position': held_pos1_uid,
             'date_from': '',
             'date_to': '',
             },
            {'signatureNumber': '2',
             'name': 'Name2',
             'function': '',
             'held_position': held_pos2_uid,
             'date_from': '',
             'date_to': '',
             },
        ]
        cfg.setCertifiedSignatures(certified)
        # define correct config
        default_annex_type = cfg.annexes_types.item_annexes.get('financial-analysis')
        default_annex_type.aq_parent.signed_activated = True
        annex_type = cfg.annexes_types.item_decision_annexes.get('decision-annex')
        annex_type.to_sign = True
        annex_type_uid = annex_type.UID()
        pod_template = cfg.podtemplates.itemTemplate
        pod_template.pod_formats = [u'odt', u'pdf']
        pod_template_uid = pod_template.UID()
        pod_template.store_as_annex = annex_type_uid
        pod_template.esign_signers_expr = "python: utils.get_item_esign_signatories(context)"
        self.request.form['template_uid'] = unicode(pod_template_uid)
        self.request.form['output_format'] = u'odt'

        # create meeting with items
        self.changeUser('pmManager')
        meeting = self._createMeetingWithItems()
        item = meeting.get_items(ordered=True)[0]
        return cfg, annex_type, pod_template, pod_template_uid, item, meeting, held_pos1, held_pos2

    def _setup_template_annex(self):
        """Create an ODS POD template, without odt_file, using the annex of type
           "item-annex" as template and an item created by pmCreator1,
           see tests/template_annex.ods, it renders every data: texts, the
           decision as XHTML ("xhtml"), the address lines ("text") and images."""
        cfg = self.meetingConfig
        annex_type = cfg.annexes_types.item_annexes.get('item-annex')
        original_member_id = self.member.getId()
        # POD templates may only be created by a Zope admin
        self.changeUser('admin')
        pod_template = self.create(
            'ConfigurablePODTemplate',
            title='Template annex',
            tal_condition=u'',
            pod_formats=['ods'],
            pod_portal_types=[cfg.getItemTypeName()],
            template_annex_type=annex_type.UID(),
            template_annex_data_expr=u"python: {"
            u"'title': view.display('title'), "
            u"'city': u'Charleroi', "
            u"'decision': xhtml(item.getDecision()), "
            u"'address': u'Place Charles II, 14-15 & <co>\\n6000 Charleroi', "
            u"'signature_1': portal.contacts.person1.signature, "
            u"'signature_2': None}")
        self.changeUser('pmCreator1')
        item = self.create('MeetingItem', title='Item title',
                           decision='<p>Decision <strong>text</strong></p>')
        if original_member_id:
            self.changeUser(original_member_id)
        return pod_template, annex_type, item

    def _clean_categorized_elements_cache(self):
        """Annexes returned by get_categorized_elements are cached in the request."""
        cleanMemoize(self.portal, prefixes=["collective.iconifiedcategory.get_categorized_elements"])

    def _setupItemWithAdvice(self):
        """Create an item and adds an advice to it."""
        cfg = self.meetingConfig
        cfgItemWF = self.wfTool.getWorkflowsFor(cfg.getItemTypeName())[0]
        item_initial_state = self.wfTool[cfgItemWF.getId()].initial_state

        cfg.setItemAdviceStates((item_initial_state, ))
        cfg.setItemAdviceEditStates((item_initial_state, ))
        self.changeUser('pmCreator1')
        item = self.create('MeetingItem')
        item.setOptionalAdvisers((self.vendors_uid, ))
        item.update_local_roles()
        self.changeUser('pmReviewer2')
        advice = createContentInContainer(
            item,
            self.tool._advicePortalTypeForAdviser(self.vendors_uid),
            **{'advice_group': self.vendors_uid,
               'advice_type': u'positive',
               'advice_comment': richtextval(u'My comment')})
        return item, advice

    def _setUpGroupsInCharge(self, item, groups=[]):
        """As group in charge is an adaptable method, it may be setup differently."""
        if not groups:
            groups = [self.vendors_uid]
        item.setGroupsInCharge(groups)
        item.update_local_roles()

    def _setUpCommitteeEditor(self, cfg):
        """Will setup "pmCreator2" as committee_1 editor."""
        cfg_committees = cfg.getCommittees()
        cfg_committees[0]['enable_editors'] = "1"
        cfg.setCommittees(cfg_committees)
        notify(ObjectEditedEvent(cfg))
        self._addPrincipalToGroup(
            'pmCreator2', "{0}_{1}".format(cfg.getId(), 'committee_1'))

    def _tearDownGroupsInCharge(self, item):
        """If group in charge is overrided, it may be setup differently."""
        item.setGroupsInCharge([])

    def _select_organization(self, org_uid, remove=False):
        """Select organization in ORGANIZATIONS_REGISTRY."""
        select_organization(org_uid, remove=remove)
        self.cleanMemoize()

    def _enablePrevalidation(self, cfg, enable_extra_suffixes=False):
        """Enable the 'prevalidated' state in MeetingConfig.itemWFValidationLevels."""
        currentUser = self.member.getId()
        self.changeUser('admin')
        itemWFValidationLevels = cfg.getItemWFValidationLevels()
        itemWFValidationLevels[1]['suffix'] = 'prereviewers'
        itemWFValidationLevels[2]['enabled'] = '1'
        if enable_extra_suffixes:
            itemWFValidationLevels[2]['extra_suffixes'] = ['reviewers']
        cfg.setItemWFValidationLevels(itemWFValidationLevels)
        notify(ObjectEditedEvent(cfg))
        self.changeUser(currentUser)

    def _updateItemValidationLevel(self, cfg, level=None, enable=True, **kwargs):
        """Utility method that enable/disable item validation levels."""
        currentUser = self.member.getId()
        self.changeUser('admin')
        itemValLevels = cfg.getItemWFValidationLevels()
        for itemValLevel in itemValLevels:
            if not level or itemValLevel['state'] == level:
                itemValLevel['enabled'] = enable and '1' or '0'
                for k in itemValLevel.keys():
                    if k in kwargs:
                        itemValLevel[k] = kwargs[k]
        cfg.setItemWFValidationLevels(itemValLevels)
        notify(ObjectEditedEvent(cfg))
        self.changeUser(currentUser)

    def _enableItemValidationLevel(self, cfg, level=None, suffix=None):
        """Enable one or every item validation levels."""
        kwargs = {}
        if level is not None:
            kwargs['level'] = level
        if suffix is not None:
            kwargs['suffix'] = suffix
        self._updateItemValidationLevel(cfg, enable=True, **kwargs)

    def _disableItemValidationLevel(self, cfg, level=None, suffix=None):
        """Disable one or every item validation levels."""
        kwargs = {}
        if level is not None:
            kwargs['level'] = level
        if suffix is not None:
            kwargs['suffix'] = suffix
        self._updateItemValidationLevel(cfg, enable=False, **kwargs)

    def _setUpOrderedContacts(
            self,
            meeting_attrs=('attendees', 'excused', 'absents', 'signatories', ),
            item_attrs=('itemInitiator', )):
        """ """
        # login to be able to query held_positions for orderedContacts vocabulary
        self.changeUser('siteadmin')
        cfg = self.meetingConfig
        cfg.setUsedMeetingAttributes(meeting_attrs)
        cfg.setUsedItemAttributes(item_attrs)
        ordered_contacts = cfg.getField('orderedContacts').Vocabulary(cfg).keys()
        cfg.setOrderedContacts(ordered_contacts)
        logout()

    def _setItemToWaitingAdvices(self, item, transition):
        """Done to be overrided, sometimes it is necessary to do something more to be able
           to set item to 'waiting_advices'."""
        self.do(item, transition)

    def _userAbleToBackFromWaitingAdvices(self, currentState):
        """Return username able to back from waiting advices."""
        if currentState == 'itemcreated_waiting_advices':
            return 'pmCreator1'
        else:
            return 'pmReviewer1'

    def _afterItemCreatedWaitingAdviceWithPrevalidation(self, item):
        """Made to be overrided..."""
        return

    def _setUpCommittees(self, attendees=True):
        """Setup use of committees with attendees/signatories or assembly/signatures."""
        # avoid circular import problems
        from Products.PloneMeeting.content.meeting import default_committees
        from Products.PloneMeeting.tests.PloneMeetingTestCase import DefaultData
        cfg = self.meetingConfig
        if attendees:
            to_enable = ["committees", "committees_attendees", "committees_signatories"]
            to_disable = ["committees_assembly", "committees_signatures"]
        else:
            to_enable = ["committees", "committees_assembly", "committees_signatures"]
            to_disable = ["committees_attendees", "committees_signatories"]
        self._enableField(to_enable, related_to="Meeting")
        self._enableField(to_disable, related_to="Meeting", enable=False)
        cfg.setOrderedCommitteeContacts((self.hp1_uid, self.hp2_uid, self.hp3_uid))
        cfg_committees = cfg.getCommittees()
        cfg_committees[0]['default_assembly'] = "Default assembly"
        cfg_committees[0]['default_signatures'] = "Line 1,\r\nLine 2\r\nLine 3,\r\nLine 4"
        cfg_committees[0]['default_place'] = "Default place"
        cfg_committees[0]['default_attendees'] = [self.hp1_uid, self.hp2_uid]
        cfg_committees[0]['default_signatories'] = [self.hp2_uid, self.hp3_uid]
        cfg.setCommittees(cfg_committees)
        meeting = self.create('Meeting', committees=default_committees(DefaultData(cfg)))
        meeting.committees[0]['committee_observations'] = richtextval('<p>Committee observations</p>')
        return meeting

    def _setUpDefaultItemWFValidationLevels(self, cfg):
        """Setup default itemWFValidationLevels for given p_cfg,
           used to avoid a custom profile breaking the tests."""
        # make sure we use default itemWFValidationLevels,
        # useful when test executed with custom profile
        defValues = MeetingConfigDescriptor.get()
        cfg.setItemWFValidationLevels(deepcopy(defValues.itemWFValidationLevels))
        notify(ObjectEditedEvent(cfg))

    def _setupLabelsEditableWhenItemEditable(self, cfg, enable=True):
        """Setup labels only editable when item editable."""
        self._enableField('labels')
        labelsConfig = cfg.getLabelsConfig()
        if enable:
            labelsConfig[0]['edit_groups'] = []
            labelsConfig[0]['edit_access_on'] = 'python: cfg.isManager(cfg) or '\
                'checkPermission("Modify portal content", context)'
            labelsConfig[0]['edit_access_on_cache'] = '0'
        else:
            labelsConfig[0]['edit_groups'] = [
                'suffix_proposing_group_creators',
                'suffix_proposing_group_prereviewers',
                'suffix_proposing_group_reviewers']
            labelsConfig[0]['edit_access_on'] = ""
            labelsConfig[0]['edit_access_on_cache'] = '1'
        cfg.setLabelsConfig(labelsConfig)

    def _enable_ftw_labels(self, cfg, add_follow_up=False):
        self._enableField('labels')
        self.changeUser('pmCreator1')
        labeljar = getAdapter(cfg, ILabelJar)
        labeljar.add('Label1', 'green', False)
        labeljar.add('Label2', 'red', False)
        if add_follow_up:
            labeljar.add('Needed follow-up', 'orange', False)
            labeljar.add('Provided follow-up', 'green-light', False)
        return labeljar

    def _setupFollowUp(self, cfg):
        """Configure followUp labels."""
        self._enable_ftw_labels(cfg, add_follow_up=True)
        self._enableField(['neededFollowUp', 'providedFollowUp'])
        config = list(cfg.getLabelsConfig())
        # needed-follow-up
        new_config = deepcopy(config[0])
        new_config['label_id'] = "needed-follow-up"
        new_config['edit_groups'] = ["configgroup_meetingmanagers"]
        # everyone can see except powerobservers/restrictedpowerobservers
        new_config['view_groups'] = [
            "configgroup_powerobservers", "configgroup_restrictedpowerobservers"]
        new_config['view_groups_excluding'] = '1'
        config.append(new_config)
        # provided-follow-up
        new_config = deepcopy(config[0])
        new_config['label_id'] = "provided-follow-up"
        new_config['edit_access_on'] = "python: not utils.fieldIsEmpty('providedFollowUp', item)"
        new_config['edit_access_on_cache'] = "0"
        config.append(new_config)
        cfg.setLabelsConfig(config)

    def _setupItemFieldsConfig(self, field_name, cfg=None, view=None, edit=None):
        """Configure MeetingConfig.itemFieldsConfig."""
        cfg = cfg or self.meetingConfig
        config = cfg.getItemFieldsConfig()
        field_config = [row for row in config if row['name'] == field_name]
        if not field_config:
            raise ValueError("field_name {0} config does not exist".format(field_name))
        field_config = field_config[0]
        if view is not None:
            field_config['view'] = view
        if edit is not None:
            field_config['edit'] = edit
        cfg.setItemFieldsConfig(config)
