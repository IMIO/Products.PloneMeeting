# -*- coding: utf-8 -*-
"""POD templates using an annex of the element as template.

When ConfigurablePODTemplate.template_annex_type is defined, the document is
rendered from the annex of this type instead of the POD template file.
The annex is uploaded by users, so it is untrusted, its POD expressions and
statements are evaluated with RestrictedPython and the only names available are:
- the texts, images and XHTML returned by the Zope admin defined
  ConfigurablePODTemplate.template_annex_data_expr;
- "document", the appy function, to insert an image of the data, for example
  "do cell from+ document(content=signature, wrapInPara=False)" in an ODS,
  it may not use "at" (a file or URL of the server) nor "convertOptions";
- "xhtml", the appy function, to render the XHTML of the data, for example
  "do cell from+ xhtml(decision)", only the texts marked as XHTML with
  "xhtml" in template_annex_data_expr, without options, another text could
  hold an <img> importing a file or URL of the server;
- "text", the appy function, to render a text, for example
  "do cell from+ text(address)", without options as appy does not escape them.
Other appy functions (pod, image, ...) and builtins (len, range, ...)
are not available.
"""

from AccessControl.ZopeGuards import get_safe_globals
from AccessControl.ZopeGuards import guarded_getattr
from appy.pod.restricted import Evaluator as RestrictedEvaluator
from collective.behavior.talcondition.utils import _evaluateExpression
from collective.documentgenerator.config import NEUTRAL_FORMATS
from collective.documentgenerator.config import ODS_FORMATS
from collective.documentgenerator.config import ODT_FORMATS
from collective.iconifiedcategory.utils import get_categorized_elements
from io import BytesIO
from PIL import Image
from Products.PloneMeeting.config import PloneMeetingError
from Products.PloneMeeting.content.meeting import IMeeting
from Products.PloneMeeting.interfaces import IMeetingItem
from Products.PloneMeeting.utils import _base_extra_expr_ctx
from RestrictedPython import compile_restricted

import re
import six
import zipfile


# names usable in a template annex, besides the data and "document"
TEMPLATE_ANNEX_BUILTINS = {'None': None, 'True': True, 'False': False}

TEMPLATE_ANNEX_DATA_KEY = re.compile(r'^[a-zA-Z]\w*$')
# formats an annex used as template may be generated in, by content type
TEMPLATE_ANNEX_FORMATS = {
    'application/vnd.oasis.opendocument.text': [name for name, title in ODT_FORMATS + NEUTRAL_FORMATS],
    'application/vnd.oasis.opendocument.spreadsheet': [name for name, title in ODS_FORMATS + NEUTRAL_FORMATS],
}
# an annex is unzipped and parsed when rendered, refuse too big annexes
TEMPLATE_ANNEX_MAX_SIZE = 100 * 1024 * 1024
# arguments of appy "document" that may not be used in a template annex:
# "at" is a file or URL of the server and "convertOptions"
# are arguments given to the ImageMagick "convert" command
TEMPLATE_ANNEX_FORBIDDEN_DOCUMENT_ARGS = ('at', 'convertOptions')
# appy functions usable in a template annex, their names may not be used as data keys
TEMPLATE_ANNEX_FUNCTIONS = ('document', 'text', 'xhtml')

WRONG_DATA = u'The "template_annex_data_expr" of POD template "{0}" must return a dict, got "{1}"!'
WRONG_DATA_KEY = u'Key "{0}" returned by the "template_annex_data_expr" of POD template "{1}" ' \
    u'is not valid, it must be a name not starting with "_" and other than "document", "text" and "xhtml"!'
WRONG_DATA_VALUE = u'Value of key "{0}" returned by the "template_annex_data_expr" of POD template "{1}" ' \
    u'is a "{2}", only texts, None, images and XHTML (a text marked with "xhtml") are allowed!'
WRONG_XHTML_DATA = u'"xhtml" may only mark a text as XHTML in a "template_annex_data_expr", got a "{0}"!'
WRONG_ANNEX_SIZE = u'Annex "{0}" is too big to be used as template!'
WRONG_ANNEX_DTD = u'Annex "{0}" can not be used as template, file "{1}" contains a DTD!'
WRONG_ANNEX_PATH = u'Annex "{0}" can not be used as template, file "{1}" has an absolute path or a ".." component!'
# "<!DOCTYPE" in the encodings expat (used by appy to parse the annex) reads: UTF-8 and UTF-16,
# the other encodings it reads (latin-1, cp1252, ...) encode it like UTF-8, it refuses the others
DTD_MARKERS = tuple(u'<!DOCTYPE'.encode(encoding) for encoding in ('utf-8', 'utf-16-le', 'utf-16-be'))
WRONG_DOCUMENT_ARG = u'"{0}" may not be used with "document" in a template annex!'
WRONG_DOCUMENT_CONTENT = u'"document" may only insert an image of the data in a template annex, got a "{0}"!'
WRONG_XHTML_CONTENT = u'"xhtml" may only render the data marked as XHTML in a template annex, got a "{0}"!'
WRONG_TEXT_CONTENT = u'"text" may only render a text in a template annex, got a "{0}"!'


def _template_annex_content_types(pod_template):
    """Content types of annexes that may be generated in every format of p_pod_template."""
    formats = set(pod_template.get_available_formats())
    return [content_type for content_type, content_type_formats in TEMPLATE_ANNEX_FORMATS.items()
            if formats.issubset(content_type_formats)]


def get_template_annexes(context, pod_template):
    """Return the annexes of p_context used as template by p_pod_template, in
       their order: annexes of type p_pod_template.template_annex_type (category
       or subcategory) the current user may see, that may be generated in every
       format of p_pod_template (pod_formats)."""
    annex_type_uid = pod_template.template_annex_type
    return [context.get(infos['id']) for infos in get_categorized_elements(
            context,
            sort_on='getObjPositionInParent',
            filters={'contentType': _template_annex_content_types(pod_template)})
            if annex_type_uid in (infos['category_uid'], infos['subcategory_uid'])]


def _has_dtd(xml):
    """Does p_xml contain a DTD, whatever its encoding (see DTD_MARKERS)?"""
    return any(marker in xml for marker in DTD_MARKERS)


def check_template_annex(annex):
    """Raise if the ODF (odt/ods) file of p_annex is too big (the sizes declared
       in the zip are not trusted, the files are read up to TEMPLATE_ANNEX_MAX_SIZE),
       contains a file with an absolute path or a ".." component (appy unzips it
       without checking paths, it would be written outside the unzip folder) or
       contains a DTD (expat used by appy does not protect against entities expansion)."""
    odf_file = zipfile.ZipFile(BytesIO(annex.file.data))
    if sum(info.file_size for info in odf_file.infolist()) > TEMPLATE_ANNEX_MAX_SIZE:
        raise PloneMeetingError(WRONG_ANNEX_SIZE.format(annex.getId()))
    size_left = TEMPLATE_ANNEX_MAX_SIZE
    for info in odf_file.infolist():
        if info.filename.startswith('/') or '..' in info.filename.split('/'):
            raise PloneMeetingError(WRONG_ANNEX_PATH.format(annex.getId(), info.filename))
        data = odf_file.open(info).read(size_left + 1)
        size_left -= len(data)
        if size_left < 0:
            raise PloneMeetingError(WRONG_ANNEX_SIZE.format(annex.getId()))
        if info.filename.endswith('.xml') and _has_dtd(data):
            raise PloneMeetingError(WRONG_ANNEX_DTD.format(annex.getId(), info.filename))


class TemplateAnnexImage(object):
    """An image of the data, converted to PNG, it may only be given to
       "document", its attributes are not accessible in a template annex."""

    def __init__(self, data):
        image = Image.open(BytesIO(data))
        if image.mode not in ('1', 'L', 'LA', 'P', 'RGB', 'RGBA'):
            image = image.convert('RGBA')
        png = BytesIO()
        image.save(png, 'PNG')
        self.data = png.getvalue()


class TemplateAnnexXhtml(object):
    """A text of the data marked as XHTML with "xhtml" in template_annex_data_expr,
       it may only be given to "xhtml", its attributes are not accessible in a
       template annex, so the annex may only render unchanged marked texts."""

    def __init__(self, data):
        if not isinstance(data, six.string_types):
            raise PloneMeetingError(WRONG_XHTML_DATA.format(type(data).__name__))
        self.data = data


def _is_image(value):
    """An image is an object having data and an image content type, like a NamedImage."""
    return hasattr(value, 'data') and (getattr(value, 'contentType', None) or '').startswith('image/')


def get_template_annex_data(context, pod_template, view):
    """Evaluate p_pod_template.template_annex_data_expr on p_context and
       return the data: texts, None, images as TemplateAnnexImage and texts
       marked as XHTML with "xhtml" (TemplateAnnexXhtml) in the expression.
       p_view is the document generation helper view, available in the
       expression as "view" like in POD templates, to use its print methods.
       The expression is trusted as it is edited with the POD template file
       whose statements are not restricted, only the annex is untrusted.
       An empty expression means no data, otherwise raise if the expression
       does not return a dict of valid keys and values."""
    extra_expr_ctx = _base_extra_expr_ctx(
        context, {'pod_template': pod_template, 'view': view, 'xhtml': TemplateAnnexXhtml})
    # usual names, like in other expressions
    if IMeetingItem.providedBy(context):
        extra_expr_ctx['item'] = context
    elif IMeeting.providedBy(context):
        extra_expr_ctx['meeting'] = context
    data = _evaluateExpression(
        context,
        expression=pod_template.template_annex_data_expr or u'',
        extra_expr_ctx=extra_expr_ctx,
        # returned when the expression is empty
        empty_expr_is_true={},
        raise_on_error=True,
        # helper view methods have no security declarations
        trusted=True)
    if not isinstance(data, dict):
        raise PloneMeetingError(WRONG_DATA.format(pod_template.getId(), type(data).__name__))
    data = dict(data)
    for key, value in list(data.items()):
        if not isinstance(key, six.string_types) or \
           not TEMPLATE_ANNEX_DATA_KEY.match(key) or key in TEMPLATE_ANNEX_FUNCTIONS:
            raise PloneMeetingError(WRONG_DATA_KEY.format(key, pod_template.getId()))
        if _is_image(value):
            data[key] = TemplateAnnexImage(value.data)
        elif value is not None and not isinstance(value, six.string_types + (TemplateAnnexXhtml, )):
            raise PloneMeetingError(WRONG_DATA_VALUE.format(key, pod_template.getId(), type(value).__name__))
    return data


def _template_annex_document(import_document):
    """Return the appy "document" function (p_import_document) only
       able to insert an image of the data in a template annex."""

    def document(content=None, **kwargs):
        for name in TEMPLATE_ANNEX_FORBIDDEN_DOCUMENT_ARGS:
            if name in kwargs:
                raise PloneMeetingError(WRONG_DOCUMENT_ARG.format(name))
        if content is None:
            # no image, for example a person without signature
            return ''
        if not isinstance(content, TemplateAnnexImage):
            raise PloneMeetingError(WRONG_DOCUMENT_CONTENT.format(type(content).__name__))
        kwargs['format'] = 'png'
        return import_document(content=content.data, **kwargs)
    return document


def _template_annex_xhtml(render_xhtml):
    """Return the appy "xhtml" function (p_render_xhtml) only able to render
       the data marked as XHTML in a template annex, without options."""

    def xhtml(content):
        if content is None:
            return ''
        if not isinstance(content, TemplateAnnexXhtml):
            raise PloneMeetingError(WRONG_XHTML_CONTENT.format(type(content).__name__))
        return render_xhtml(content.data)
    return xhtml


def _template_annex_text(render_text):
    """Return the appy "text" function (p_render_text) only able to render
       a text in a template annex, without options (prefix, tags, CSS classes)
       as appy escapes the text but inserts them as is in the XHTML it renders."""

    def text(content):
        if content is None:
            return ''
        if not isinstance(content, six.string_types):
            raise PloneMeetingError(WRONG_TEXT_CONTENT.format(type(content).__name__))
        return render_text(content)
    return text


class TemplateAnnexEvaluator(RestrictedEvaluator):
    """appy evaluator for template annexes: expressions are evaluated with
       RestrictedPython and Zope guards, the only names available are the
       given p_data keys, TEMPLATE_ANNEX_FUNCTIONS ("document", "text" and "xhtml")
       and TEMPLATE_ANNEX_BUILTINS (None, True, False)."""

    def __init__(self, data):
        # only keep the hooks used by RestrictedPython (_getitem_, _getiter_, ...)
        # other packages add names to the Zope safe globals ("sequence", ...)
        custom = dict([(name, value) for name, value in get_safe_globals().items()
                       if name.startswith('_')])
        custom['__builtins__'] = TEMPLATE_ANNEX_BUILTINS
        custom['_getattr_'] = guarded_getattr
        RestrictedEvaluator.__init__(self, custom=custom)
        self.data = data
        self.compiled = {}

    def updateContext(self, context):
        """Called by appy once it added its own functions (xhtml, document,
           pod, ...) to p_context: only keep the data, "document", "text"
           and "xhtml" wrapped and the evaluator that appy uses internally."""
        evaluator = context['_eval_']
        functions = {'document': _template_annex_document(context['document']),
                     'text': _template_annex_text(context['text']),
                     'xhtml': _template_annex_xhtml(context['xhtml'])}
        context.clear()
        context.update(self.data)
        context.update(functions)
        context['_eval_'] = evaluator
        RestrictedEvaluator.updateContext(self, context)

    def run(self, expr, context):
        """Evaluate p_expr, cache compiled expressions as appy evaluates
           the same expressions many times (in loops for example)."""
        code = self.compiled.get(expr)
        if code is None:
            code = self.compiled[expr] = compile_restricted(expr, '<string>', 'eval')
        return eval(code, context)
