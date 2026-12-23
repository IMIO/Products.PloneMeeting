# -*- coding: utf-8 -*-
#
# File: indexes.py
#
# GNU General Public License (GPL)
#

from collective.contact.core.content.organization import IOrganization
from collective.iconifiedcategory.content.subcategory import ISubcategory
from collective.iconifiedcategory.indexes import content_category_uid
from collective.iconifiedcategory.utils import get_category_object
from datetime import datetime
from imio.annex.content.annex import IAnnex
from imio.helpers import EMPTY_STRING
from imio.helpers.content import _contained_objects
from imio.helpers.content import base_getattr
from imio.helpers.content import safe_delattr
from imio.history.utils import getLastWFAction
from imio.pyutils.utils import safe_encode
from OFS.interfaces import IItem
from plone import api
from plone.indexer import indexer
from Products.PloneMeeting.config import ALL_ADVISERS_GROUP_VALUE
from Products.PloneMeeting.config import HIDDEN_DURING_REDACTION_ADVICE_VALUE
from Products.PloneMeeting.config import ITEM_INITIATOR_INDEX_PATTERN
from Products.PloneMeeting.config import ITEM_NO_PREFERRED_MEETING_VALUE
from Products.PloneMeeting.config import NOT_GIVEN_ADVICE_VALUE
from Products.PloneMeeting.config import REINDEX_NEEDED_MARKER
from Products.PloneMeeting.content.meeting import IMeeting
from Products.PloneMeeting.interfaces import IMeetingContent
from Products.PloneMeeting.interfaces import IMeetingItem
from Products.PloneMeeting.utils import anonymized_text_indexing
from Products.PloneMeeting.utils import get_annexes
from Products.PloneMeeting.utils import get_anonymized_css_classes
from Products.PloneMeeting.utils import get_datagridfield_column_value
from Products.PluginIndexes.common.UnIndex import _marker


REAL_ORG_UID_PATTERN = 'real_org_uid__{0}'
DELAYAWARE_ROW_ID_PATTERN = 'delay_row_id__{0}'


@indexer(IItem)
def getConfigId(obj):
    """
      Indexes the MeetingConfig id.
    """
    tool = api.portal.get_tool('portal_plonemeeting')
    cfg = tool.getMeetingConfig(obj)
    return cfg and cfg.getId() or EMPTY_STRING


@indexer(IMeetingItem)
def getTakenOverBy(obj):
    """
      Indexes the takenOverBy with a special value when empty,
      in faceted filters, query on empty value is ignored...
    """
    takenOverBy = obj.getTakenOverBy()
    if not takenOverBy:
        takenOverBy = EMPTY_STRING
    return takenOverBy


@indexer(IMeeting)
def sortable_title(obj):
    """
      Indexes the sortable_title of meeting based on meeting.date
    """
    return obj.date.strftime('%Y%m%d%H%M')


@indexer(IMeeting)
def meeting_date(obj):
    """
      Indexes the meeting.date
    """
    return obj.date


@indexer(IMeetingItem)
def title_or_id(obj):
    """
      Indexes the title_or_id, used in the referencebrowser popup
    """
    return obj.title_or_id(withTypeName=False)


@indexer(IMeetingContent)
def previous_review_state(obj):
    """
      Indexes the previous review_state, aka the review_state before current review_state
    """
    previous_action = None
    event = getLastWFAction(obj, transition='before_last')
    if event:
        previous_action = event['review_state']
    return previous_action or _marker


@indexer(IMeetingContent)
def pm_technical_index(obj):
    """
    This index is made to hold various technical informations:
    - "reindex_needed" is used to know if a reindex must occurs during night tasks;
    - "item_initiator_..." will hold MeetingItem.itemInititors values to ease
      removing a held_position that is not used;
    - "item_linked_items_reorder_needed" is used to know if reordering linked items
      is needed on some items, this is the case when items that were already linked
      togheter are presented to a meeting as linked items are sorted by meeting date;
    - ...
    """
    res = []
    if base_getattr(obj, REINDEX_NEEDED_MARKER, False):
        res.append(REINDEX_NEEDED_MARKER)
    if obj.__class__.__name__ == "MeetingItem":
        for hp_uid in obj.getItemInitiator():
            res.append(ITEM_INITIATOR_INDEX_PATTERN.format(hp_uid))
    return res or _marker


def _anonymized_css_classes(obj):
    """CSS classes of content anonymized for some power observers
       in the MeetingConfig of p_obj, see MeetingConfig.cssTransforms."""
    tool = api.portal.get_tool('portal_plonemeeting')
    cfg = tool.getMeetingConfig(obj)
    return get_anonymized_css_classes(cfg) if cfg else []


@indexer(IMeetingItem)
def Description(obj):
    """
      Make sure to use 'text/plain' version of description field as it is normally
      a TextField and that we store HTML data into it for MeetingItem.
      Words of content anonymized for some power observers are prefixed,
      see utils.anonymized_text_indexing.
    """
    with anonymized_text_indexing(_anonymized_css_classes(obj)):
        return obj.Description(mimetype='text/plain')


@indexer(IMeetingItem)
def getCopyGroups(obj):
    """
      Compute copyGroups and restrictedCopyGroups to take auto copyGroups into account.
      restrictedCopyGroups are prefixed by restricted__ so it can be displayed differently
      in dashboard filter and column.
    """
    return obj.getAllCopyGroups(auto_real_plone_group_ids=True) + \
        obj.getAllRestrictedCopyGroups(auto_real_plone_group_ids=True) or EMPTY_STRING


@indexer(IMeetingItem)
def reviewProcessInfo(obj):
    """
      Compute a reviewProcessInfo, this concatenate the group managing item
      and the item review_state so it can be queryable in the catalog.
    """
    item_state = obj.query_state()
    tool = api.portal.get_tool('portal_plonemeeting')
    cfg = tool.getMeetingConfig(obj)
    return '%s__reviewprocess__%s' % (
        obj.get_orgs_managing_item(cfg, item_state, only_group_managing_item=True),
        item_state)


@indexer(IMeetingItem)
def meeting_uid(obj):
    """
      Store the linked meeting UID.
    """
    # we use same 'None' value as for getPreferredMeeting so we may use the same
    # vocabulary in the meeting date/preferred meeting date faceted filters
    res = ITEM_NO_PREFERRED_MEETING_VALUE
    meeting_uid = obj.getMeeting(only_uid=True)
    if meeting_uid:
        res = meeting_uid
    return res


@indexer(IMeetingItem)
def item_meeting_date(obj):
    """
      Store the linked meeting date.
    """
    res = []
    meeting = obj.getMeeting()
    if meeting:
        res = meeting.date
    else:
        # for sorting it is necessary to have a date
        res = datetime(1950, 1, 1)
    return res


@indexer(IMeetingItem)
def getGroupsInCharge(obj):
    """
      Indexes the groupsInCharge attribute but do not include auto groups
      as it is stored on obj
    """
    return obj.getGroupsInCharge(includeAuto=False) or EMPTY_STRING


@indexer(IMeetingItem)
def preferred_meeting_uid(obj):
    """
      Store the preferredMeeting.
    """
    preferredMeeting = obj.getPreferredMeeting()
    return preferredMeeting


@indexer(IMeetingItem)
def preferred_meeting_date(obj):
    """
      Store the preferredMeeting date.
    """
    res = []
    preferredMeeting = obj.getPreferredMeeting(theObject=True)
    if preferredMeeting:
        res = preferredMeeting.date
    else:
        res = datetime(1950, 1, 1)
    return res or _marker


@indexer(IItem)
def sentToInfos(obj):
    """
      Index other meetingConfigs the item will be/has been cloned to.
      We append :
      - __clonable_to to a meetingConfig id the item is clonable to;
      - __cloned_to to a meetingConfig id the item is cloned to.
      An item that does not have to be send to another meetingConfig
      will receive the 'not_to_be_cloned_to' value so we can filter it out.
    """
    res = []
    clonableTo = obj.getOtherMeetingConfigsClonableTo()
    clonableToEmergency = obj.getOtherMeetingConfigsClonableToEmergency()
    clonedTo = obj._getOtherMeetingConfigsImAmClonedIn()
    for cfgId in clonableTo:
        if cfgId not in clonedTo:
            term_suffix = '__clonable_to'
            if cfgId in clonableToEmergency:
                term_suffix = '__clonable_to_emergency'
            res.append(cfgId + term_suffix)
    for cfgId in clonedTo:
        term_suffix = '__cloned_to'
        if cfgId in clonableToEmergency:
            term_suffix = '__cloned_to_emergency'
        res.append(cfgId + term_suffix)
    if not clonableTo and not clonedTo:
        res.append('not_to_be_cloned_to')
    return res or _marker


def SearchableText(obj):
    """
      Contained annex title and scan_id are indexed in the SearchableText.
      Words of content anonymized for some power observers are prefixed,
      see utils.anonymized_text_indexing.
    """
    res = []
    with anonymized_text_indexing(_anonymized_css_classes(obj)):
        res.append(obj.SearchableText())
    for annex in get_annexes(obj):
        res.append(annex.Title())
        scan_id = getattr(annex, "scan_id", None)
        if scan_id:
            # we need utf-8, when edited thru the UI, scan_id is stored as unicode
            res.append(safe_encode(scan_id))
    res = ' '.join(res)
    return res or _marker


@indexer(IMeetingItem)
def SearchableText_item(obj):
    # remove reindex needed marker
    safe_delattr(obj, REINDEX_NEEDED_MARKER)
    return SearchableText(obj)


@indexer(IAnnex)
def SearchableText_annex(obj):
    return _marker


@indexer(IMeetingItem)
def send_to_authority(obj):
    """
      Index the MeetingItem.sendToAuthority to be searchable in a faceted navigation.
    """
    if obj.getSendToAuthority():
        return '1'
    else:
        return '0'


@indexer(IMeetingItem)
def item_is_signed(obj):
    """
      Index the getItemIsSigned but in a faceted boolean compatible way.
    """
    if obj.getItemIsSigned():
        return '1'
    return '0'


@indexer(IMeetingItem)
def to_discuss(obj):
    """
      Index the getToDiscuss but in a faceted boolean compatible way.
    """
    if obj.getToDiscuss():
        return '1'
    return '0'


@indexer(IMeetingItem)
def annexes_index(obj):
    """
      Unique index with data relative to stored annex:
      - the annex type uid (content_category_uid);
      - to_print :
        - 'not_to_print' if contains annex not to print;
        - 'to_print' otherwise;
      - confidential :
        - 'not_confidential' if contains not confidential annexes;
        - 'confidential' otherwise;
      - publishable :
        - 'not_publishable' if contains not publishable annexes;
        - 'publishable' otherwise;
      - to_sign/signed :
        - 'not_to_sign' if contains not to sign annex;
        - 'to_sign' if contains to_sign but not signed annexes;
        - 'signed' if contains signed annexes.
      - finally the combined values "annex_type_uid__attr_value".
      When annex uses a subcategory, both the category uid and the
      subcategory uid are considered as annex type uids.
    """
    res = []
    # use objectValues because with events order, an annex
    # could be added but still not registered in the categorized_elements dict
    for annex in get_annexes(obj):
        annex_type_uids = _annex_type_uids(annex)
        attr_values = [
            'to_print' if annex.to_print else 'not_to_print',
            'confidential' if annex.confidential else 'not_confidential',
            'publishable' if annex.publishable else 'not_publishable',
        ]
        # to_sign/signed
        if annex.to_sign:
            attr_values.append('signed' if annex.signed else 'to_sign')
        else:
            attr_values.append('not_to_sign')
        res += annex_type_uids
        res += attr_values
        res += [annex_type_uid + '__' + attr_value
                for annex_type_uid in annex_type_uids
                for attr_value in attr_values]
    # remove duplicates
    return list(set(res))


def _annex_type_uids(annex):
    """Return the annex type uids of given p_annex, so the category uid and,
       if annex uses a subcategory, the subcategory uid."""
    try:
        # use annex as context so annex type is looked up in the
        # relevant annexes group (item_annexes, item_decision_annexes, ...)
        category = get_category_object(annex, annex.content_category)
    except KeyError:
        return []
    res = [category.category_uid]
    if ISubcategory.providedBy(category):
        res.append(category.UID())
    return res


@indexer(IItem)
def templateUsingGroups(obj):
    """
      Index used to build the item templates tree.
      If not attribute 'templateUsingGroups' (so not a MeetingItem)
      or a MeetingItem with no selected templateUsingGroups.
      In the query, we will query '__nothing_selected__' + organizations the current
      user is creator for.
    """
    if obj.meta_type == 'MeetingItem':
        templateUsingGroups = obj.getTemplateUsingGroups()
        return templateUsingGroups and templateUsingGroups or ('__nothing_selected__', )
    elif obj.portal_type == 'Folder':
        return ('__folder_in_itemtemplates__', )
    return _marker


def _to_coded_adviser_index(obj, org_uid, advice_infos):
    """Build an 'index' version of the adviser state so it is searchable and so on."""
    def _computeSuffixFor(org_uid, advice_infos, advice_type):
        '''
          Compute the suffix that will be appended depending on advice state.
        '''
        suffixes = []
        # still not given but still giveable?  Not giveable?  Delay exceeded? Asked again?
        if advice_type in (NOT_GIVEN_ADVICE_VALUE,
                           'asked_again',
                           HIDDEN_DURING_REDACTION_ADVICE_VALUE):
            if obj._adviceDelayIsTimedOut(org_uid):
                # delay is exceeded, advice was not given
                suffixes.append('_advice_delay_exceeded')
            else:
                # does the relevant organization may add the advice in current item state?
                if advice_infos['advice_addable']:
                    suffixes.append('_advice_not_given')
                elif advice_infos['advice_editable']:
                    if advice_type == 'asked_again':
                        suffixes.append('_advice_asked_again')
                    elif advice_type == HIDDEN_DURING_REDACTION_ADVICE_VALUE:
                        suffixes.append('_advice_{0}'.format(HIDDEN_DURING_REDACTION_ADVICE_VALUE))
                else:
                    suffixes.append('_advice_not_giveable')

        if advice_infos['type'] != NOT_GIVEN_ADVICE_VALUE:
            # if advice was given, is it still editable or not?
            # we return the current advice review_state
            # by default, a still editable advice is 'advice_under_edit'
            # and a no more editable advice is 'advice_given'
            advice_obj = getattr(obj, advice_infos['advice_id'])
            suffixes.append('_%s' % advice_obj.query_state())
        return suffixes

    res = []
    isDelayAware = advice_infos['delay'] and True or False
    # compute suffixes
    # we compute the 'advice_type' to take into account 'hidden_during_redaction'
    advice_type = obj._shownAdviceTypeFor(advice_infos)
    suffixes = _computeSuffixFor(org_uid, advice_infos, advice_type)
    # we also index the 'real_org_uid_' so we can query who we asked
    # advice to, without passing the advice state
    for suffix in suffixes:
        if isDelayAware:
            res.append('delay__' + org_uid + suffix)
            res.append('delay__' + org_uid + suffix + '__' + advice_type)
            # 'delay_row_id_'
            delay_row_id = DELAYAWARE_ROW_ID_PATTERN.format(advice_infos['row_id'])
            res.append(delay_row_id)
            # 'delay_row_id_' with suffixed advice_type
            res.append(delay_row_id + '__' + advice_type)
        else:
            res.append(org_uid + suffix)
            res.append(org_uid + suffix + '__' + advice_type)
            # 'real_org_uid_'
            real_org_uid = REAL_ORG_UID_PATTERN.format(org_uid)
            res.append(real_org_uid)
            # 'real_org_uid_' with suffixed advice_type
            res.append(real_org_uid + '__' + advice_type)
    # userids
    tmp_res = list(res)
    # still need to check if key userids is there for older adviceIndex without userids
    if advice_infos.get('userids', None):
        for userid in advice_infos['userids']:
            for elt in tmp_res:
                res.append('{0}__userid__{1}'.format(elt, userid))
    else:
        # add a special value when advice only asked to entire advisers group
        for elt in tmp_res:
            res.append('{0}__userid__{1}'.format(elt, ALL_ADVISERS_GROUP_VALUE))

    # advice_type
    if advice_type not in res:
        res.append(advice_type)
    return res


@indexer(IMeetingItem)
def indexAdvisers(obj):
    """
      Build the index specifying advices to give.
      Values are different if it is a delay-aware or not advice :
      Delay-aware advice is like "delay__[developers_UID]_advice_not_given":
      - delay__ specifies that it is a delay-aware advice;
      - [developers_UID] is the UID of the organization the advice is asked to;
      Non delay-aware advice is like "[developers_UID]_advice_not_given".
      In both cases (delay-aware or not), we have a suffix :
        - '_advice_not_giveable' for advice not given and not giveable;
        - '_advice_not_given' for advice not given/asked again but giveable;
        - '_advice_delay_exceeded' for delay-aware advice not given but
           no more giveable because of delay exceeded;
    """
    if not hasattr(obj, 'adviceIndex'):
        return _marker

    res = []
    for org_uid, advice_infos in obj.adviceIndex.iteritems():
        adviceHolder = obj
        # use original advice data if advice is inherited
        if obj.adviceIsInherited(org_uid):
            advice_infos = obj.getInheritedAdviceInfo(org_uid)
            # when an advice is inherited from an already inherited advice,
            # when pasting new item, the predecessor is still not set so no adviceHolder
            # is available, in this case, we continue as item will be reindexed after
            if not advice_infos:
                continue
            adviceHolder = advice_infos['adviceHolder']
        res += _to_coded_adviser_index(adviceHolder, org_uid, advice_infos)
    # remove double entry, it could be the case for the 'advice_type' alone
    res = list(set(res))
    res.sort()
    # store something when no advices. Query with 'not' in ZCatalog>=3 will retrieve it.
    if not res:
        res.append('_')
    return res


@indexer(IOrganization)
def get_full_title(obj):
    '''By default we hide the "My organization" level, but not in the indexed
       value as it is used in the contact widget.'''
    return obj.get_full_title(force_separator=True)


@indexer(IMeetingItem)
def contained_uids_item(obj):
    """
      Indexes the UID of every contained elements.
    """
    return [contained.UID() for contained in _contained_objects(obj)] or _marker


@indexer(IMeeting)
def contained_uids_meeting(obj):
    """
      Indexes the UID of every contained elements.
    """
    return [contained.UID() for contained in _contained_objects(obj)] or _marker


@indexer(IMeetingItem)
def content_category_uid_item(obj):
    """
      Indexes the content_category of every contained elements.
    """
    return content_category_uid(obj)


@indexer(IMeetingItem)
def committees_index_item(obj):
    """
      Indexes the committees of an item into "committees_index" index.
    """
    return obj.getCommittees() or EMPTY_STRING


@indexer(IMeeting)
def committees_index_meeting(obj):
    """
      Indexes the committees of a meeting into "committees_index" index.
    """
    return get_datagridfield_column_value(obj.committees, "row_id") or EMPTY_STRING


@indexer(IMeeting)
def getCategory(obj):
    """
      Indexes the category under name "getCategory" for Meetings.
    """
    # can not index "None"
    return obj.category or _marker
