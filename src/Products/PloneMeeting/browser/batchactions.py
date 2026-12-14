# -*- coding: utf-8 -*-

from collective.eeafaceted.batchactions import _ as _CEBA
from collective.eeafaceted.batchactions.browser.viewlets import BatchActionsViewlet
from collective.eeafaceted.batchactions.browser.views import BaseARUOBatchActionForm
from collective.eeafaceted.batchactions.browser.views import BaseBatchActionForm
from collective.eeafaceted.batchactions.browser.views import DeleteBatchActionForm
from collective.eeafaceted.batchactions.browser.views import LabelsBatchActionForm
from collective.eeafaceted.batchactions.browser.views import TransitionBatchActionForm
from collective.eeafaceted.batchactions.utils import cannot_modify_field_msg
from collective.eeafaceted.batchactions.utils import is_permitted
from collective.eeafaceted.batchactions.utils import listify_uids
from collective.iconifiedcategory.utils import get_categorized_elements
from collective.z3cform.select2.widget.widget import SingleSelect2FieldWidget
from imio.annex.browser.views import DownloadAnnexesBatchActionForm
from imio.annex.browser.views import DownloadElementsAnnexesBatchActionForm
from imio.annex.browser.views import ExportPDFBatchActionForm
from imio.annex.widgets.checkbox import OrderableCheckBoxFieldWidget
from imio.esign.adapters import ISignable
from imio.esign.config import get_esign_registry_enabled
from imio.helpers.content import get_vocab
from imio.helpers.content import get_vocab_values
from imio.helpers.content import uuidToObject
from imio.zamqp.pm.utils import next_scan_id_pm
from natsort import humansorted
from operator import attrgetter
from plone import api
from plone.app.textfield import RichText
from plone.formwidget.masterselect import MasterSelectBoolField
from Products.CMFCore.permissions import ManagePortal
from Products.CMFCore.permissions import ModifyPortalContent
from Products.CMFCore.permissions import ReviewPortalContent
from Products.CMFPlone.utils import safe_unicode
from Products.PloneMeeting import logger
from Products.PloneMeeting.browser.annexes import _filters_from_referer
from Products.PloneMeeting.browser.annexes import _split_annex_types_filter
from Products.PloneMeeting.config import NO_COMMITTEE
from Products.PloneMeeting.config import PMMessageFactory as _
from Products.PloneMeeting.content.advice import _advice_type_default
from Products.PloneMeeting.content.meeting import IMeeting
from Products.PloneMeeting.esign.utils import get_session_title
from Products.PloneMeeting.ftw_labels.utils import filter_access_global_labels
from Products.PloneMeeting.interfaces import IMeetingDashboardBatchActionsMarker
from Products.PloneMeeting.interfaces import IMeetingItem
from Products.PloneMeeting.utils import _add_advice
from Products.PloneMeeting.utils import addDataChange
from Products.PloneMeeting.utils import displaying_available_items
from Products.PloneMeeting.utils import is_operational_user
from Products.PloneMeeting.utils import rememberPreviousData
from Products.PloneMeeting.widgets.pm_richtext import PMRichTextFieldWidget
from z3c.form.browser.radio import RadioFieldWidget
from z3c.form.contentprovider import ContentProviders
from z3c.form.field import Fields
from z3c.form.interfaces import IFieldsAndContentProvidersForm
from zope import schema
from zope.browserpage.viewpagetemplatefile import ViewPageTemplateFile
from zope.contentprovider.provider import ContentProviderBase
from zope.i18n import translate
from zope.interface import implements
from zope.interface import provider
from zope.schema._bootstrapinterfaces import IContextAwareDefaultFactory
from zope.schema.vocabulary import SimpleVocabulary


#
#
#  New batch actions
#
#

class DisplaySignersProvider(ContentProviderBase):
    """
      This ContentProvider will display signers that will
      be used in stored pod templates.
    """
    template = \
        ViewPageTemplateFile('templates/display_signers.pt')

    def __init__(self, context, request, view):
        super(DisplaySignersProvider, self).__init__(
            context, request, view)
        self.__parent__ = view
        self.portal = api.portal.get()
        self.portal_url = self.portal.absolute_url()
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(self.context)

    def get_session_title(self):
        """Return the session title."""
        # we have {sign_id} in session title, replace it
        session_title = get_session_title(self.cfg, self.pod_template, self.context)
        next_scan_id = next_scan_id_pm()
        next_scan_id = next_scan_id[0:7] + "00..."
        return session_title.replace("{sign_id}", next_scan_id)

    def show_manage_signatories(self):
        """Show the "Configure signatories" link ?"""
        return self.__parent__.cfg.isManager(self.__parent__.cfg)

    def render(self):
        error_msg = None
        self.signers = self.__parent__.form.signers
        self.raw_signers = self.__parent__.form.raw_signers
        self.show_esign = self.__parent__.form.show_esign
        self.output_format = self.__parent__.form.output_format
        self.pod_template = self.__parent__.form.pod_template
        self.annex_type = self.__parent__.form.annex_type
        # only available when no error and
        # esign expr defined and output_format is 'pdf' and
        # annex type used by stored generated document is correctly configured
        if self.__parent__.form.signers_error_msg is not None:
            error_msg = translate(
                msgid='store_podtemplate_as_annex_signers_error',
                mapping={'msg': self.__parent__.form.signers_error_msg},
                domain='PloneMeeting',
                context=self.request,
                default="Not able to get signer, error is: \"${msg}\".")
        elif self.pod_template.esign_signers_expr and self.output_format != u'pdf':
            error_msg = translate(
                msgid='store_podtemplate_as_annex_output_format_error',
                mapping={'outputformat': self.output_format},
                domain='PloneMeeting',
                context=self.request,
                default="Only available when using output format PDF!")
        elif self.annex_type.to_sign is False:
            error_msg = translate(
                msgid='store_podtemplate_as_annex_type_error',
                mapping={'annex_type_url': self.annex_type.absolute_url()},
                domain='PloneMeeting',
                context=self.request,
                default="Selected annex type must be \"to sign\" by default, "
                "check annex type at \"${annex_type_url}\"!")
        if error_msg is not None:
            api.portal.show_message(
                error_msg, request=self.request, type='warning')
        return self.template()


def compute_signers(obj, pod_template):
    """ """
    signers = []
    raw_signers = {}
    # esign is enabled if globally enabled and if configured for pod_template
    esign_enabled = pod_template.esign_signers_expr and get_esign_registry_enabled() or False
    signers_error_msg = None
    # eSign signers
    if esign_enabled:
        try:
            # raw signers
            raw_signers = ISignable(obj).get_raw_signers(pod_template=pod_template)
            signers = ISignable(obj).get_signers(pod_template=pod_template)
        except ValueError as msg:
            signers_error_msg = msg
    return signers, raw_signers, signers_error_msg, esign_enabled, \
        uuidToObject(pod_template.store_as_annex, unrestricted=True)


@provider(IContextAwareDefaultFactory)
def pod_template_default(context):
    """
      Default value is the first storable pod_template.
    """
    values = get_vocab_values(
        context,
        'Products.PloneMeeting.vocabularies.itemtemplatesstorableasannexvocabulary')
    return values and values[0] or None


def get_pod_template_infos(value, cfg):
    """
      Return POD template of p_cfg decoding value that is like "deliberation__output_format__odt".
    """
    # value can be a list
    if hasattr(value, '__iter__'):
        value = value[0]
    template_id, output_format = value.split('__output_format__')
    pod_template = getattr(cfg.podtemplates, template_id)
    return pod_template, output_format


@provider(IContextAwareDefaultFactory)
def annexes_default(context):
    """Select every annex types by default."""
    values = get_vocab_values(
        context,
        'Products.PloneMeeting.vocabularies.every_contained_annexes_to_sign_vocabulary')
    return values or []


class MeetingStoreItemsPodTemplateAsAnnexBatchActionForm(BaseBatchActionForm):

    label = _CEBA("Store POD template as annex")
    button_with_icon = True
    # this give also access to MeetingManagers when meeting is closed
    available_permission = ReviewPortalContent
    implements(IFieldsAndContentProvidersForm)
    contentProviders = ContentProviders()
    contentProviders['signers'] = DisplaySignersProvider
    contentProviders['signers'].position = 3

    def __init__(self, context, request):
        super(MeetingStoreItemsPodTemplateAsAnnexBatchActionForm, self).__init__(
            context, request)
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(context)

    def available(self):
        """ """
        # super() will check for self.available_permission
        if self.cfg.getMeetingItemTemplatesToStoreAsAnnex() and \
           super(MeetingStoreItemsPodTemplateAsAnnexBatchActionForm, self).available():
            return True

    @property
    def description(self):
        """ """
        descr = super(MeetingStoreItemsPodTemplateAsAnnexBatchActionForm, self).description
        descr = translate(descr, domain=descr.domain, context=self.request)
        descr += translate(
            'store_pod_template_as_annex_batch_action_descr',
            domain="collective.eeafaceted.batchactions",
            context=self.request)
        return descr

    def _selected_pod_template_value(self):
        """The POD template selected in the form, the overlay is opened again with
           the selected POD template when another one is selected (see plonemeetingpopups.js),
           or the default one when the form is displayed the first time."""
        values = get_vocab_values(
            self.context,
            'Products.PloneMeeting.vocabularies.itemtemplatesstorableasannexvocabulary')
        selected = self.request.form.get('form.widgets.pod_template') or []
        # the select widget submits a list
        if not hasattr(selected, '__iter__'):
            selected = [selected]
        selected = [value for value in selected if value in values]
        if selected:
            return selected[0]
        return pod_template_default(self.context)

    def _update(self):
        self.signers = []
        self.raw_signers = {}
        brains = self.brains
        self.esign_enabled = False
        self.signers_error_msg = None
        # the form may be displayed without selected items, when it is not opened
        # in an overlay, "Cancel" redirects to the form itself without items
        self.pod_template, self.output_format = get_pod_template_infos(
            self._selected_pod_template_value(), self.cfg)
        self.annex_type = uuidToObject(self.pod_template.store_as_annex, unrestricted=True)
        if self.brains:
            item = brains[0].getObject()
            self.signers, self.raw_signers, self.signers_error_msg, \
                self.esign_enabled, self.annex_type = compute_signers(item, self.pod_template)

        self.show_esign = self.esign_enabled and not self.signers_error_msg and \
            self.output_format == u'pdf' and self.annex_type.to_sign
        self.fields += Fields(schema.Choice(
            __name__='pod_template',
            title=_(u'POD template to annex'),
            vocabulary='Products.PloneMeeting.vocabularies.itemtemplatesstorableasannexvocabulary',
            defaultFactory=pod_template_default))
        # eSign related fields
        if self.show_esign:
            self.fields += Fields(MasterSelectBoolField(
                __name__='add_to_sign_session',
                title=_(u'title_add_to_sign_session'),
                description=_('descr_add_to_sign_session'),
                required=False,
                slave_fields=(
                    {'masterID': 'form-widgets-add_to_sign_session-0',
                     'slaveID': '#formfield-form-widgets-annexes',
                     'name': 'annexes',
                     'action': 'show',
                     'hide_values': 1,
                     },
                ),
                default=True))

            self.fields += Fields(schema.List(
                __name__='annexes',
                title=_(u'title_annexes_to_add_to_sign_session'),
                description=_('descr_annexes_to_add_to_sign_session'),
                value_type=schema.Choice(
                    vocabulary='Products.PloneMeeting.vocabularies.every_contained_annexes_to_sign_vocabulary'),
                defaultFactory=annexes_default,
                required=True))
            self.fields["annexes"].widgetFactory = OrderableCheckBoxFieldWidget

        self.fields += Fields(schema.Choice(
            __name__='store_generated_document',
            title=_(u'title_store_generated_document'),
            description=_("descr_store_generated_document"),
            required=True,
            default='1',
            vocabulary=u"Products.PloneMeeting.vocabularies.store_generated_document_vocabulary",
        ))

    def _apply(self, **data):
        """ """
        pod_template, output_format = get_pod_template_infos(data['pod_template'], self.cfg)
        num_of_generated_templates = 0
        self.request.set('store_as_annex', '1')
        store_generated_document = data.get('store_generated_document', '1')
        add_to_sign_session = data.get('add_to_sign_session', False)
        annex_uids = data.get('annexes', [])
        for brain in self.brains:
            item = brain.getObject()
            generation_view = item.restrictedTraverse('@@document-generation')
            annex_infos = get_categorized_elements(
                item, uids=annex_uids, filters={'to_sign': True, 'signed': False})
            annex_ids = [annex_info['id'] for annex_info in annex_infos]
            # res is None or a string (error msg)
            res = generation_view(
                template_uid=pod_template.UID(),
                output_format=output_format,
                store_generated_document=store_generated_document,
                add_to_sign_session=add_to_sign_session,
                annex_ids_to_add_to_session=annex_ids,
                return_portal_msg_code=True)
            if not res:
                if store_generated_document != '0':
                    num_of_generated_templates += 1
            else:
                # log error
                msgid, mapping = res
                msg = translate(
                    msgid=msgid,
                    domain='PloneMeeting',
                    mapping=mapping,
                    context=self.request)
                # display the real reason between parenthesis if any
                if mapping.get('reason'):
                    msg = u"{0} ({1})".format(msg, mapping['reason'])
                logger.info(u'Could not generate POD template {0} using output '
                            u'format {1} for item at {2} : {3}'.format(
                    pod_template.getId(), output_format, '/'.join(item.getPhysicalPath()), msg))
                api.portal.show_message(msg, request=self.request, type='error')

        msg = translate('stored_item_template_as_annex',
                        domain="PloneMeeting",
                        mapping={'number_of_annexes': num_of_generated_templates},
                        context=self.request,
                        default="Stored ${number_of_annexes} annexes.")
        api.portal.show_message(msg, request=self.request)
        self.request.set('store_as_annex', '0')


class UpdateLocalRolesBatchActionForm(BaseBatchActionForm):

    label = _CEBA("Update accesses for selected elements")
    available_permission = ManagePortal
    button_with_icon = False

    def __init__(self, context, request):
        super(UpdateLocalRolesBatchActionForm, self).__init__(context, request)
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(context)

    def _apply(self, **data):
        """ """
        uids = listify_uids(data['uids'])
        self.tool.update_all_local_roles(brains=self.brains, log=False, redirect=False)
        msg = translate('update_selected_elements',
                        domain="PloneMeeting",
                        mapping={'number_of_elements': len(uids)},
                        context=self.request,
                        default="Updated accesses for ${number_of_elements} element(s).")
        api.portal.show_message(msg, request=self.request)


class PMBaseARUOBatchActionForm(BaseARUOBatchActionForm):
    """ """

    # we manage reindex with update_local_roles in _apply here under
    indexes = []

    def available(self):
        """Only available when using the item attr to users having operational
           roles in the application.
           This is essentially done to hide this to (restricted)powerobservers
           and to non MeetingManagers on the meeting_view."""
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(self.context)
        return self.modified_attr_name in self.cfg.getUsedItemAttributes() and \
            is_operational_user(self.context)

    def _apply(self, **data):
        updated = super(PMBaseARUOBatchActionForm, self)._apply(**data)
        for item in updated:
            item.update_local_roles()


class UpdateGroupsInChargeBatchActionForm(PMBaseARUOBatchActionForm):
    """ """

    label = _CEBA("Update groups in charge for selected elements")
    modified_attr_name = "groupsInCharge"
    required = True

    def available(self):
        """If not available, check if it should be made available to
        MeetingManagers when using
        MeetingConfig.includeGroupsInChargeDefinedOnProposingGroup or
        MeetingConfig.includeGroupsInChargeDefinedOnCategory."""
        res = super(UpdateGroupsInChargeBatchActionForm, self).available()
        if not res:
            if (self.cfg.getIncludeGroupsInChargeDefinedOnProposingGroup() or
                self.cfg.getIncludeGroupsInChargeDefinedOnCategory()) and \
               self.tool.isManager(self.cfg):
                res = True
        return res

    def _vocabulary(self):
        return 'Products.PloneMeeting.vocabularies.itemgroupsinchargevocabulary'


class BaseUpdateCopyGroupsBatchActionForm(PMBaseARUOBatchActionForm):
    """Base class to update copyGroups or restrictedCopyGroups."""

    required = False
    restricted = False

    def _selectable_copy_groups(self):
        return self.cfg.getSelectableRestrictedCopyGroups() if self.restricted \
            else self.cfg.getSelectableCopyGroups()

    def available(self):
        """Not available if no selectable copy groups, this is the case when
           copy groups are only set automatically (organization.as_copy_group_on)."""
        return super(BaseUpdateCopyGroupsBatchActionForm, self).available() and \
            bool(self._selectable_copy_groups())

    def _vocabulary(self):
        return get_vocab(
            self.context,
            'Products.PloneMeeting.vocabularies.copygroupsvocabulary',
            restricted=self.restricted,
            include_both=False)


class UpdateCopyGroupsBatchActionForm(BaseUpdateCopyGroupsBatchActionForm):
    """ """

    label = _CEBA("Update copy groups for selected elements")
    modified_attr_name = "copyGroups"


class UpdateRestrictedCopyGroupsBatchActionForm(BaseUpdateCopyGroupsBatchActionForm):
    """ """

    label = _CEBA("Update restricted copy groups for selected elements")
    modified_attr_name = "restrictedCopyGroups"
    restricted = True

    def available(self):
        """Field restrictedCopyGroups is only editable by MeetingManagers."""
        return super(UpdateRestrictedCopyGroupsBatchActionForm, self).available() and \
            self.tool.isManager(self.cfg)


class UpdateCommitteesBatchActionForm(PMBaseARUOBatchActionForm):
    """ """

    label = _CEBA("Update committees for selected elements")
    modified_attr_name = "committees"
    indexes = ["committees_index"]
    required = True

    def available(self):
        """Field "committees" is not an optionnal field, this is controlled
           from the attributes enabled on the meeting.
           Make it available only to MeetingManagers."""
        tool = api.portal.get_tool('portal_plonemeeting')
        cfg = tool.getMeetingConfig(self.context)
        return self.modified_attr_name in cfg.getUsedMeetingAttributes() and \
            tool.isManager(cfg)

    def _validate(self, obj, values):
        """Can not use NO_COMMITTEE together with another value."""
        res = super(UpdateCommitteesBatchActionForm, self)._validate(obj, values)
        if res:
            if len(values) > 1 and NO_COMMITTEE in values:
                api.portal.show_message(
                    _("can_not_select_no_committee_and_committee"),
                    request=self.request)
                res = False
        return res

    def _vocabulary(self):
        return 'Products.PloneMeeting.vocabularies.item_selectable_committees_vocabulary'


class UpdateProposingGroupBatchActionForm(BaseBatchActionForm):
    """Update the proposingGroup of selected items, only available to real Managers."""

    label = _CEBA("Update proposing group for selected elements")
    available_permission = ManagePortal
    button_with_icon = False

    def __init__(self, context, request):
        super(UpdateProposingGroupBatchActionForm, self).__init__(context, request)
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(context)

    @property
    def field_name(self):
        """Fields proposingGroup and proposingGroupWithGroupInCharge are exclusive."""
        if 'proposingGroupWithGroupInCharge' in self.cfg.getUsedItemAttributes():
            return 'proposingGroupWithGroupInCharge'
        return 'proposingGroup'

    def _vocabulary(self):
        """Every organizations selectable in the MeetingConfig."""
        orgs = self.tool.get_selectable_orgs(self.cfg, only_selectable=False)
        # use the vocabulary factory used by the item field
        vocab_name = 'Products.PloneMeeting.vocabularies.userproposinggroupsvocabulary'
        if self.field_name == 'proposingGroupWithGroupInCharge':
            vocab_name = 'Products.PloneMeeting.vocabularies.userproposinggroupswithgroupsinchargevocabulary'
        factory = get_vocab(self.context, vocab_name, only_factory=True)
        term_values, terms = factory._terms_for_orgs(orgs)
        if 'proposingGroup' not in self.cfg.getItemFieldsToKeepConfigSortingFor():
            terms = humansorted(terms, key=attrgetter('title'))
        return SimpleVocabulary(terms)

    @property
    def description(self):
        """Warn when selected items do not have the same proposing group."""
        description = super(UpdateProposingGroupBatchActionForm, self).description
        if not getattr(self, 'same_proposing_group', True):
            description = translate(description, context=self.request) + translate(
                'proposing_group_batch_action_different_proposing_groups',
                domain='PloneMeeting',
                context=self.request,
                default=u"<p class='discreet'><strong>Warning</strong>, selected elements "
                        u"must have the same proposing group, modify your selection.</p>")
        return description

    def _update(self):
        # selected items must have the same proposing group, this is checked
        # on proposingGroup only even when using proposingGroupWithGroupInCharge
        self.same_proposing_group = len(set([brain.getProposingGroup for brain in self.brains])) <= 1
        self.do_apply = self.same_proposing_group and is_permitted(self.brains)
        if not self.same_proposing_group:
            return
        self.fields += Fields(schema.Choice(
            __name__='proposing_group',
            title=_(u'PloneMeeting_label_{0}'.format(self.field_name)),
            description=(not self.do_apply and cannot_modify_field_msg or u''),
            vocabulary=self._vocabulary(),
            required=self.do_apply))
        self.fields["proposing_group"].widgetFactory = SingleSelect2FieldWidget

    def _apply(self, **data):
        """ """
        value = data['proposing_group']
        for brain in self.brains:
            item = brain.getObject()
            field = item.getField(self.field_name)
            if field.get(item) == value:
                continue
            # remember previous data so a data change is added to history
            item._v_previousData = rememberPreviousData(item, self.field_name)
            # setProposingGroup (also called by setProposingGroupWithGroupInCharge)
            # will mark what needs to be updated in the REQUEST
            # (groupsInCharge, committees, item reference)
            field.getMutator(item)(value)
            indexes = ['getProposingGroup', 'getGroupsInCharge']
            indexes += item.update_committees()
            # will update groupsInCharge, local roles and call onEdit
            # item is not considered modified, keep the modification date
            item._update_after_edit(idxs=indexes, notify_modified=False)
            addDataChange(item)


@provider(IContextAwareDefaultFactory)
def advice_type_default(context):
    """
      Default value is the current item number.
    """
    return _advice_type_default(
        context.REQUEST['PUBLISHED'].advice_portal_type, context)


class AddAdviceBatchActionForm(BaseBatchActionForm):
    """ """

    label = _CEBA("Add common advice for selected elements")
    button_with_icon = True
    advice_portal_type = "meetingadvice"
    overlay = None

    def __init__(self, context, request):
        super(AddAdviceBatchActionForm, self).__init__(
            context, request)
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(context)

    def available(self):
        """Available if using advices and current user is an adviser
           able to add a self.advice_portal_type."""
        # super() will check for self.available_permission
        res = super(AddAdviceBatchActionForm, self).available() and \
            self.cfg.getUseAdvices()
        if res:
            # check if user can add a "meetingadvice" portal_type
            # so it is not displayed to advisers able to add other
            # advice_portal_types than "meetingadvice"
            custom_adviser_org_uids = [
                k for k, v in self.tool.get_extra_adviser_infos().items()
                if v['portal_type'] != self.advice_portal_type]
            adviser_org_uids = self.tool.get_orgs_for_user(suffixes=['advisers'])
            return bool(set(adviser_org_uids).difference(custom_adviser_org_uids))

    def _advice_group_vocabulary(self):
        """ """
        res = []
        for brain in self.brains:
            item = brain.getObject()
            res.append(item.getAdvicesGroupsInfosForUser(
                compute_to_edit=False, compute_power_advisers=False)[0])
        # keep intersection, so advices addable on every items
        adviser_uids = []
        if res:
            adviser_uids = list(set(res[0]).intersection(*res))
        return get_vocab(
            self.context,
            'Products.PloneMeeting.content.advice.advice_group_vocabulary',
            advice_portal_type=self.advice_portal_type,
            alterable_advice_org_uids=adviser_uids)

    def _advice_type_vocabulary(self):
        """ """
        return get_vocab(
            self.context,
            'Products.PloneMeeting.content.advice.advice_type_vocabulary',
            advice_portal_type=self.advice_portal_type)

    def _update(self):
        advice_groups = self._advice_group_vocabulary()
        self.do_apply = len(advice_groups) > 0
        self.fields += Fields(schema.Choice(
            __name__='advice_group',
            title=_(u'title_advice_group'),
            description=(
                len(advice_groups) == 0 and
                _(u'No common or available advice group. Modify your selection.') or u''),
            vocabulary=advice_groups,
            required=len(advice_groups) > 0))

        self.fields += Fields(schema.Choice(
            __name__='advice_type',
            title=_(u'title_advice_type'),
            defaultFactory=advice_type_default,
            vocabulary=self._advice_type_vocabulary()))
        self.fields["advice_type"].widgetFactory = SingleSelect2FieldWidget

        self.fields += Fields(schema.Bool(
            __name__='advice_hide_during_redaction',
            title=_(u'title_advice_hide_during_redaction'),
            description=_(
                "If you do not want the advice to be shown immediately after redaction, you can check this "
                "box.  This will let you or other member of your group work on the advice before showing it.  "
                "Note that if you lose access to the advice (for example if the item state evolve), "
                "the advice will be considered 'Not given, was under edition'.  A manager will be able "
                "to publish it nevertheless."),
            required=False,
            default=False))
        self.fields["advice_hide_during_redaction"].widgetFactory = RadioFieldWidget

        self.fields += Fields(RichText(
            __name__='advice_comment',
            title=_(u'title_advice_comment'),
            description=_("Enter the official comment."),
            allowed_mime_types=(u"text/html", ),
            required=False))
        self.fields['advice_comment'].widgetFactory = PMRichTextFieldWidget
        self.fields += Fields(RichText(
            __name__='advice_observations',
            title=_(u'title_advice_observations'),
            description=_("Enter optionnal observations if necessary."),
            allowed_mime_types=(u"text/html", ),
            required=False))
        self.fields['advice_observations'].widgetFactory = PMRichTextFieldWidget

    def _apply(self, **data):
        """ """
        for brain in self.brains:
            _add_advice(
                brain.getObject(),
                advice_group=data['advice_group'],
                advice_type=data['advice_type'],
                advice_hide_during_redaction=data['advice_hide_during_redaction'],
                advice_comment=data['advice_comment'],
                advice_observations=data['advice_observations'],
                advice_portal_type=self.advice_portal_type)
        return


#
#
#  Overrides
#
#
class PMDeleteBatchActionForm(DeleteBatchActionForm):
    """ """

    section = "annexes"
    available_permission = ModifyPortalContent

    def __init__(self, context, request):
        super(PMDeleteBatchActionForm, self).__init__(context, request)
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(context)

    def available(self):
        """ """
        # super() will check for self.available_permission
        return "delete" in self.cfg.getEnabledAnnexesBatchActions() and \
            super(PMDeleteBatchActionForm, self).available()


class PMElementsAnnexesMixin(object):
    """Manage the "annexes" field of batch actions listing the annexes
       of selected elements (see imio.annex ElementsAnnexesMixin):
       for items, annexes and decision annexes are listed, filtered using
       the faceted "annexes" and "annex types" criteria, item title is
       displayed with the item number.
       The used annexes_vocabulary must manage the annex_type_uids parameter."""

    _cached_faceted_filters = None

    def _faceted_filters(self):
        """Annexes filters selected in the faceted "annexes" (to_sign, to_print, ...)
           and "annex types" criteria, so listed annexes are the annexes displayed
           in the dashboard.  As the batch action form is not called by the faceted,
           the faceted query is get from the referer hash.
           Returns a tuple (filters, annex_type_uids)."""
        if self._cached_faceted_filters is None:
            self._cached_faceted_filters = _split_annex_types_filter(
                _filters_from_referer(self.request.form.get('form.widgets.referer')))
        return self._cached_faceted_filters

    def _element_terms(self, element, **kwargs):
        """For items, list annexes and decision annexes, filtered using
           the faceted "annexes" and "annex types" criteria, item title
           is displayed with the item number."""
        if not IMeetingItem.providedBy(element):
            return super(PMElementsAnnexesMixin, self)._element_terms(
                element, **kwargs)
        filters, annex_type_uids = self._faceted_filters()
        kwargs.update({'include_portal_type': True,
                       'filters': filters,
                       'annex_type_uids': annex_type_uids,
                       # displayed item title is prepended with item number
                       'title_kwargs': {'withItemNumber': True}})
        terms = super(PMElementsAnnexesMixin, self)._element_terms(
            element, **kwargs)
        self.request['force_use_item_decision_annexes_group'] = True
        terms += super(PMElementsAnnexesMixin, self)._element_terms(
            element, portal_type='annexDecision', **kwargs)
        self.request['force_use_item_decision_annexes_group'] = False
        return terms


class PMExportPDFBatchActionForm(PMElementsAnnexesMixin, ExportPDFBatchActionForm):
    """Export PDF annexes of selected items as a single PDF,
       available to MeetingManagers on items dashboards and meeting view.
       Annexes to export are selected in a list of the annexes of selected items
       (annexes and decision annexes), coherent with the faceted
       "annexes" and "annex types" criteria."""

    annexes_vocabulary = u"Products.PloneMeeting.vocabularies.export_pdf_annexes_vocabulary"

    def __init__(self, context, request):
        super(PMExportPDFBatchActionForm, self).__init__(context, request)
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(context)

    def available(self):
        """ """
        # super() will check for self.available_permission
        if self.cfg.isManager(self.cfg) and \
           super(PMExportPDFBatchActionForm, self).available():
            return True

    def _error_obj_title(self, obj):
        """ """
        return obj.Title(withItemNumber=True, withItemReference=True)


class PMDownloadAnnexesBatchActionForm(DownloadAnnexesBatchActionForm):
    """ """

    def __init__(self, context, request):
        super(PMDownloadAnnexesBatchActionForm, self).__init__(context, request)
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(context)

    def available(self):
        """ """
        return "download-annexes" in self.cfg.getEnabledAnnexesBatchActions()


class PMDownloadElementsAnnexesBatchActionForm(PMElementsAnnexesMixin,
                                               DownloadElementsAnnexesBatchActionForm):
    """Download annexes of selected items or meetings, available on dashboards
       when "download-annexes" is enabled in MeetingConfig.enabledAnnexesBatchActions.
       Annexes are stored in a folder or prefixed by the element name, see _element_name."""

    annexes_vocabulary = u"Products.PloneMeeting.vocabularies.download_annexes_vocabulary"
    include_item_reference = False

    def __init__(self, context, request):
        super(PMDownloadElementsAnnexesBatchActionForm, self).__init__(context, request)
        self.tool = api.portal.get_tool('portal_plonemeeting')
        self.cfg = self.tool.getMeetingConfig(context)

    def available(self):
        """ """
        return "download-annexes" in self.cfg.getEnabledAnnexesBatchActions()

    def _update(self):
        """Add the "include_item_reference" field when selected elements are items,
           so everywhere but on the meetings dashboard."""
        super(PMDownloadElementsAnnexesBatchActionForm, self)._update()
        if not IMeetingDashboardBatchActionsMarker.providedBy(self.context):
            self.fields += Fields(
                schema.Bool(__name__='include_item_reference',
                            title=_(u'title_include_item_reference'),
                            description=_(u'descr_include_item_reference'),
                            default=False,
                            required=False))
            self.fields["include_item_reference"].widgetFactory = RadioFieldWidget

    def _apply(self, **data):
        """ """
        self.include_item_reference = bool(data.get('include_item_reference'))
        return super(PMDownloadElementsAnnexesBatchActionForm, self)._apply(**data)

    def _element_name(self, element):
        """Name used as folder name or filename prefix in the Zip file:
           - for a meeting, the meeting date in an orderable way,
             like "2026-03-12 20h00";
           - for an item, the title prepended with the item number
             when the item is in a meeting, like "12. Item title",
             and with the item reference when "include_item_reference",
             like "12. [Ref. 20260312/12] Item title"."""
        if IMeeting.providedBy(element):
            return safe_unicode(element.date.strftime('%Y-%m-%d %Hh%M'))
        if IMeetingItem.providedBy(element):
            return safe_unicode(element.Title(
                withItemNumber=True, withItemReference=self.include_item_reference))
        return safe_unicode(element.Title())

    def _zip_folder_name(self, element):
        """ """
        return self._element_name(element)

    def _zip_filename_prefix(self, element):
        """ """
        return self._element_name(element)


class PMLabelsBatchActionForm(LabelsBatchActionForm):
    """ """

    def available(self):
        """Only available when labels are enabled."""
        tool = api.portal.get_tool('portal_plonemeeting')
        cfg = tool.getMeetingConfig(self.context)
        return 'labels' in cfg.getUsedItemAttributes()

    def _filter_labels_vocabulary(self, jar):
        return filter_access_global_labels(jar, mode='edit')

    def _can_change_labels(self):
        view = None
        for brain in self.brains:
            obj = brain.getObject()
            # only instanciate view one time and change context
            if view is None:
                view = obj.restrictedTraverse('@@labeling')
            view.context = obj
            if not view.can_edit:
                return False
        return True


class PMTransitionBatchActionForm(TransitionBatchActionForm):
    """ """

    def available(self):
        """Only available to users having operational roles in the application.
           This is essentially done to hide this to (restricted)powerobservers
           and to non MeetingManagers on the meeting_view."""
        return is_operational_user(self.context)


#
#
#  Viewlets
#
#
class PMMeetingBatchActionsViewlet(BatchActionsViewlet):
    """ """
    def available(self):
        """Not available on the 'available items' when displayed on a meeting."""
        if displaying_available_items(self.context):
            return False
        return True


class AnnexesBatchActionsViewlet(BatchActionsViewlet):
    """ """

    section = "annexes"

    def available(self):
        """ """
        return True

    @property
    def select_item_name(self):
        """Manage fact that in the annexes, there are 2 tables
          (annexes and decision annexes) that use a different name
          for the checkbox column."""
        value = None
        if self.request.get('categorized_tab').portal_type == 'annexDecision':
            value = "select_item_annex_decision"
        else:
            value = super(AnnexesBatchActionsViewlet, self).select_item_name
        return value
