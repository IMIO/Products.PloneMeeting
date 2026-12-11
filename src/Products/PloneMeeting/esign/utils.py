# -*- coding: utf-8 -*-
#
# File: utils.py
#

from collective.behavior.talcondition.utils import _evaluateExpression
from collective.contact.plonegroup.utils import get_person_from_userid
from imio.esign import manage_session_perm
from imio.esign.adapters import ISignable
from imio.esign.utils import add_files_to_session
from imio.esign.utils import get_session_annotation
from imio.esign.utils import may_remove_session_files
from imio.helpers.cache import get_current_user_id
from imio.helpers.utils import is_pdf
from imio.zamqp.pm.utils import next_scan_id_pm
from plone import api
from Products.CMFPlone.utils import safe_unicode
from Products.PloneMeeting.browser.views import get_contact_from_position_type
from Products.PloneMeeting.config import ESIGN_SESSION_TITLE_PATTERN
from Products.PloneMeeting.config import ESIGNWATCHERS_GROUP_SUFFIX
from Products.PloneMeeting.config import MEETINGMANAGERS_GROUP_SUFFIX
from Products.PloneMeeting.config import PMMessageFactory as _
from Products.PloneMeeting.utils import _base_extra_expr_ctx
from Products.PloneMeeting.utils import reindex_object
from zope.annotation import IAnnotations
from zope.i18n import translate


def get_item_esign_signatories(obj, listify=False, signature_numbers=['1', '2'], certified=True, **kwargs):
    """Helper to get "item" signatories respecting the esign expected format."""
    if certified:
        # certified signatures
        return obj.getCertifiedSignatures(listify=listify, signature_numbers=signature_numbers, **kwargs)
    else:
        # item meeting signatures
        signers = obj.get_item_signatories(the_objects=True)
        # sort and keep given p_signature_numbers
        sorted_signers = [signer[0] for signer in sorted(signers.items(), key=lambda x: int(x[1]))
                          if not signature_numbers or signer[1] in signature_numbers]
        return get_esign_signatories(sorted_signers, signature_numbers=signature_numbers)


def get_meeting_esign_signatories(obj, signature_numbers=['1', '2'], **kwargs):
    """Helper to get "meeting" signatories respecting the esign expected format."""
    # use meeting.get_signatories that keeps order
    signers = obj.get_signatories(the_objects=True)
    # sort and keep given p_signature_numbers
    sorted_signers = [signer[0] for signer in sorted(signers.items(), key=lambda x: int(x[1]))
                      if not signature_numbers or signer[1] in signature_numbers]
    return get_esign_signatories(sorted_signers, signature_numbers=signature_numbers)


def get_advice_esign_signatories(obj, userid, signature_numbers=['1', '2'], position_types=[], **kwargs):
    """Helper to get "advice" signatories respecting the esign expected format."""
    hp = get_contact_from_position_type(obj, userid, position_types=position_types)
    return get_esign_signatories([hp], signature_numbers=signature_numbers)


def get_cfg_esign_signatories(cfg, signature_numbers=['1', '2'], **kwargs):
    """Helper to get "meeting" signatories respecting the esign expected format."""
    return cfg.getCertifiedSignatures(computed=True, signature_numbers=signature_numbers, **kwargs)


def get_esign_signatories(hps, signature_numbers=['1', '2']):
    """Helper that will format given p_hps to the required esign signatories format."""
    res = {}
    signature_numbers = signature_numbers or [str(num) for num in range(1, len(hps) + 1)]
    for signature_number in signature_numbers:
        # check in case we have less hps than asked signature_numbers
        index = signature_numbers.index(signature_number)
        if len(hps) <= index:
            break
        hp = hps[index]
        res[signature_number] = {}
        res[signature_number]['held_position'] = hp
        res[signature_number]['name'] = hp.get_person_title(include_person_title=False)
        res[signature_number]['shortname'] = hp.get_person_short_title(abbreviate_firstname=True)
        res[signature_number]['function'] = hp.get_prefix_for_gender_and_number(include_value=True)
        res[signature_number]['shortfunction'] = hp.get_label()
    return res


def esign_access_groups():
    """Return groups of the user giving access to sessions.
       MeetingManagers and eSign watchers have access."""
    tool = api.portal.get_tool('portal_plonemeeting')
    return tool.get_filtered_plone_groups_for_user(
        suffixes=[MEETINGMANAGERS_GROUP_SUFFIX, ESIGNWATCHERS_GROUP_SUFFIX])


def may_manage_session(session_id=None):
    """Is current user able to manage (send, delete, recreate) sessions?
       The "imio.esign: Manage Sessions" permission is given to MeetingManagers,
       that are MeetingManager on portal_plonemeeting for every MeetingConfig,
       so when a p_session_id is given, the permission is checked on the
       MeetingConfig the session was created for (that does not acquire local roles)."""
    tool = api.portal.get_tool('portal_plonemeeting')
    obj = tool
    if session_id is not None and str(session_id).isdigit():
        session = get_session_annotation()["sessions"].get(int(session_id), {})
        obj = tool.get(session.get("cfg_id", ""), tool)
    return api.user.has_permission(manage_session_perm, obj=obj)


def get_session_title(cfg, pod_template, obj, annex=None):
    """ """
    # use custom session title if defined on pod template, else use common session title
    esign_session_title_expr = pod_template.esign_session_title_expr and \
        pod_template.esign_session_title_expr.strip()
    if esign_session_title_expr:
        extra_expr_ctx = _base_extra_expr_ctx(
            obj, {'pod_template': pod_template, 'annex': annex})
        session_title = _evaluateExpression(
            obj,
            expression=esign_session_title_expr,
            roles_bypassing_expression=[],
            extra_expr_ctx=extra_expr_ctx,
            raise_on_error=True)
    else:
        session_title = cfg.Title(include_config_group=True)
    return _(ESIGN_SESSION_TITLE_PATTERN % safe_unicode(session_title))


def get_not_finalized_session_id(annex_uid):
    """Return the id of the esign session not in state "finalized" the annex
       with p_annex_uid is in, None if it is not in such a session.
       imio.esign stores the session id of every file in its "uids" mapping,
       so we do not have to walk every sessions."""
    annot = get_session_annotation()
    session_id = annot["uids"].get(annex_uid)
    session = annot["sessions"].get(session_id)
    if session is not None and session["state"] != "finalized":
        return session_id


def get_annex_esign_session(annex):
    """Return the esign session p_annex is in, whatever its state, None if it is not in a session."""
    # do not use get_session_annotation as it would create
    # the annotation if it does not exist (write on read)
    annot = IAnnotations(api.portal.get()).get("imio.esign")
    if annot:
        return annot["sessions"].get(annot["uids"].get(annex.UID()))


def may_change_annex_in_esign_session(annex):
    """May the current user edit or delete p_annex regarding the esign session it is in?
       Not when the session is live in Paraphéo as this would de-synchronize local
       and distant session files, except for a Manager, see imio.esign may_remove_session_files."""
    session = get_annex_esign_session(annex)
    return session is None or may_remove_session_files(session)


def _add_annexes_to_sign_session(
        obj,
        annexes,
        cfg,
        pod_template,
        signers,
        seal=None,
        check_is_pdf=True,
        show_msg=False):
    """ """
    # check that file is PDF and that annex is not already in a esign session not in state "finalized"
    correct_annexes = []
    for annex in annexes:
        if check_is_pdf and not is_pdf(annex):
            api.portal.show_message(
                translate(
                    'annex_not_pdf_error',
                    domain="PloneMeeting",
                    mapping={'annex_title': safe_unicode(annex.Title())},
                    default="Annex \"${annex_title}\" must be PDF to be added to a session!",
                    context=obj.REQUEST),
                type="warning",
                request=obj.REQUEST)
            continue
        not_finalized_session_id = get_not_finalized_session_id(annex.UID())
        if not_finalized_session_id is not None:
            api.portal.show_message(
                translate(
                    'annex_already_in_not_finalized_session_error',
                    domain="PloneMeeting",
                    mapping={'annex_title': safe_unicode(annex.Title()),
                             'session_id': not_finalized_session_id},
                    default="Annex \"${annex_title}\" is already in session "
                    "\"${session_id}\" that is not finalized!",
                    context=obj.REQUEST),
                type="warning",
                request=obj.REQUEST)
            continue
        correct_annexes.append(annex)
    annexes = correct_annexes

    if not annexes:
        return

    # add a scan_id to each annex if not already the case, an existing
    # scan_id is already indexed so only reindex when setting a new one
    for annex in annexes:
        if not annex.scan_id:
            annex.scan_id = next_scan_id_pm()
            # scan_id is only an index (not a metadata), do not update every metadata
            reindex_object(annex, idxs=['scan_id'], update_metadata=0)

    # signers must be passed as a list of data with userid, email, name, label
    signers = [
        (signer['userid'], signer['email'], signer['name'], signer['function'])
        for signer in signers]
    files_uids = [annex.UID() for annex in annexes]

    # add files to session, the session title and discriminators are computed
    # with the first annex, the stored generated document when there is one
    first_annex = annexes[0]
    title = get_session_title(cfg, pod_template, obj, first_annex)
    discriminators = ISignable(obj).get_discriminators(first_annex, pod_template)
    watchers = ISignable(obj).get_watchers()
    create_session_custom_data = ISignable(obj).get_create_session_custom_data()
    sessions = add_files_to_session(
        signers,
        files_uids,
        seal=seal,
        title=title,
        discriminators=discriminators,
        watchers=watchers,
        create_session_custom_data=create_session_custom_data)
    # warnings here above are always shown, the confirmation only if p_show_msg
    if show_msg:
        api.portal.show_message(
            translate(
                'annex_added_to_sessions',
                domain="PloneMeeting",
                mapping={'session_ids': ", ".join(
                    [str(session_id) for session_id, session in sessions])},
                default="Annexes were added to the following sessions: \"${session_ids}\".",
                context=obj.REQUEST),
            request=obj.REQUEST)
    return sessions


def user_is_signer(userid=None):
    """Is given p_userid Plone userid linked to a person that
       is using a held_position as signer?"""
    userid = userid or get_current_user_id()
    person = get_person_from_userid(userid)
    if person and person.get_held_position_by_usage("signer"):
        return True
