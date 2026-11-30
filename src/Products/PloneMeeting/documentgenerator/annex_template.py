# -*- coding: utf-8 -*-
"""POD templates using an annex of the element as template.

When ConfigurablePODTemplate.template_annex_type is defined, the document is
rendered from the annex of this type instead of the POD template file.
The annex is written by item creators, so it is untrusted:
- its POD expressions and statements are evaluated with RestrictedPython and
  the only names available are the data returned by the Zope admin defined
  ConfigurablePODTemplate.template_annex_data_expr and some builtins,
  appy functions (xhtml, document, pod, ...) are not available;
- images are not available in the POD context, an image of the annex named
  like a data key is replaced by the image given in the data.
"""

from AccessControl import safe_builtins
from AccessControl.ZopeGuards import get_safe_globals
from AccessControl.ZopeGuards import guarded_getattr
from appy.pod.restricted import Evaluator as RestrictedEvaluator
from collective.behavior.talcondition.utils import _evaluateExpression
from collective.iconifiedcategory.utils import get_categorized_elements
from io import BytesIO
from lxml import etree
from PIL import Image
from Products.PloneMeeting.config import PloneMeetingError
from Products.PloneMeeting.utils import _base_extra_expr_ctx
from RestrictedPython import compile_restricted
from RestrictedPython.Limits import limited_range

import re
import six
import zipfile


# names usable in a template annex, besides the data
TEMPLATE_ANNEX_BUILTINS = dict(
    [(name, safe_builtins[name]) for name in (
        'None', 'True', 'False', 'enumerate', 'float', 'int', 'len', 'max', 'min', 'round', 'str')])
TEMPLATE_ANNEX_BUILTINS['range'] = limited_range
TEMPLATE_ANNEX_BUILTINS['sorted'] = sorted
TEMPLATE_ANNEX_BUILTINS['unicode'] = six.text_type

TEMPLATE_ANNEX_DATA_KEY = re.compile(r'^[a-zA-Z]\w*$')
TEMPLATE_ANNEX_PLAIN_TYPES = six.string_types + six.integer_types + (float, bool, type(None))
# an annex is unzipped and parsed when rendered, refuse too big annexes
TEMPLATE_ANNEX_MAX_SIZE = 100 * 1024 * 1024

DRAW_NS = 'urn:oasis:names:tc:opendocument:xmlns:drawing:1.0'
MANIFEST_NS = 'urn:oasis:names:tc:opendocument:xmlns:manifest:1.0'
SVG_NS = 'urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0'
TABLE_NS = 'urn:oasis:names:tc:opendocument:xmlns:table:1.0'
XLINK_NS = 'http://www.w3.org/1999/xlink'
ODF_XML_FILES_WITH_IMAGES = ('content.xml', 'styles.xml')
ODF_MANIFEST = 'META-INF/manifest.xml'
ODF_LENGTH = re.compile(r'^([0-9.]+)([a-z]*)$')

WRONG_DATA = u'The "template_annex_data_expr" of POD template "{0}" must return a dict, got "{1}"!'
WRONG_DATA_KEY = u'Key "{0}" returned by the "template_annex_data_expr" of POD template "{1}" ' \
    u'is not valid, it must be a name not starting with "_"!'
WRONG_DATA_VALUE = u'Value of key "{0}" returned by the "template_annex_data_expr" of POD template "{1}" ' \
    u'contains a "{2}", only text, numbers, booleans, None, lists and dicts of these and images are allowed!'
WRONG_ANNEX_SIZE = u'Annex "{0}" is too big to be used as template!'
WRONG_ANNEX_DTD = u'Annex "{0}" can not be used as template, file "{1}" contains a DTD!'


def get_template_annex(context, pod_template):
    """Return the annex of p_context used as template by p_pod_template :
       the first annex of type p_pod_template.template_annex_type (category or
       subcategory) the current user may see, having the same content type as
       the p_pod_template file, or None."""
    annex_type_uid = pod_template.template_annex_type
    for infos in get_categorized_elements(
            context,
            sort_on='getObjPositionInParent',
            filters={'contentType': pod_template.get_file().contentType}):
        if annex_type_uid in (infos['category_uid'], infos['subcategory_uid']):
            return context.get(infos['id'])


def _check_plain_value(key, value, pod_template):
    """Raise if p_value is not only made of plain values."""
    if isinstance(value, TEMPLATE_ANNEX_PLAIN_TYPES):
        return
    if isinstance(value, (list, tuple)):
        for sub_value in value:
            _check_plain_value(key, sub_value, pod_template)
        return
    if isinstance(value, dict):
        for sub_key, sub_value in value.items():
            _check_plain_value(key, sub_key, pod_template)
            _check_plain_value(key, sub_value, pod_template)
        return
    raise PloneMeetingError(WRONG_DATA_VALUE.format(key, pod_template.getId(), type(value).__name__))


def _is_image(value):
    """An image is an object having data and an image content type, like a NamedImage."""
    return hasattr(value, 'data') and (getattr(value, 'contentType', None) or '').startswith('image/')


def get_template_annex_data(context, pod_template):
    """Evaluate p_pod_template.template_annex_data_expr on p_context and
       return a tuple (data, images): images are the values that are images,
       data are the other values, only made of plain values.
       Raise if the expression does not return a dict of valid keys and values."""
    data = _evaluateExpression(
        context,
        expression=pod_template.template_annex_data_expr or u'',
        extra_expr_ctx=_base_extra_expr_ctx(context, {'pod_template': pod_template}),
        empty_expr_is_true=False,
        raise_on_error=True) or {}
    if not isinstance(data, dict):
        raise PloneMeetingError(WRONG_DATA.format(pod_template.getId(), type(data).__name__))
    data = dict(data)
    images = {}
    for key, value in list(data.items()):
        if not isinstance(key, six.string_types) or not TEMPLATE_ANNEX_DATA_KEY.match(key):
            raise PloneMeetingError(WRONG_DATA_KEY.format(key, pod_template.getId()))
        if _is_image(value):
            images[key] = data.pop(key)
        else:
            _check_plain_value(key, value, pod_template)
    return data, images


class TemplateAnnexEvaluator(RestrictedEvaluator):
    """appy evaluator for template annexes: expressions are evaluated with
       RestrictedPython and Zope guards, the only names available are the
       given p_data keys and TEMPLATE_ANNEX_BUILTINS."""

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
           pod, ...) to p_context: only keep the data and the evaluator
           that appy uses internally."""
        evaluator = context['_eval_']
        context.clear()
        context.update(self.data)
        context['_eval_'] = evaluator
        RestrictedEvaluator.updateContext(self, context)

    def run(self, expr, context):
        """Evaluate p_expr, cache compiled expressions as appy evaluates
           the same expressions many times (in loops for example)."""
        code = self.compiled.get(expr)
        if code is None:
            code = self.compiled[expr] = compile_restricted(expr, '<string>', 'eval')
        return eval(code, context)


def _parse_xml(odf_file, filename):
    """Parse p_filename of p_odf_file without resolving entities."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    return etree.fromstring(odf_file.read(filename), parser)


def _to_png(data):
    """Return image p_data as PNG data and the image size."""
    image = Image.open(BytesIO(data))
    if image.mode not in ('1', 'L', 'LA', 'P', 'RGB', 'RGBA'):
        image = image.convert('RGBA')
    png = BytesIO()
    image.save(png, 'PNG')
    return png.getvalue(), image.size


def _remove_element(element):
    """Remove p_element but keep the text that follows it."""
    parent = element.getparent()
    if element.tail:
        previous = element.getprevious()
        if previous is not None:
            previous.tail = (previous.tail or '') + element.tail
        else:
            parent.text = (parent.text or '') + element.tail
    parent.remove(element)


def _fit_frame(frame, image_size):
    """Resize p_frame so an image of p_image_size fits in it keeping its ratio."""
    width = ODF_LENGTH.match(frame.get('{%s}width' % SVG_NS, ''))
    height = ODF_LENGTH.match(frame.get('{%s}height' % SVG_NS, ''))
    if not width or not height or width.group(2) != height.group(2):
        return
    unit = width.group(2)
    ratio = min(float(width.group(1)) / image_size[0], float(height.group(1)) / image_size[1])
    frame.set('{%s}width' % SVG_NS, '%.4f%s' % (image_size[0] * ratio, unit))
    frame.set('{%s}height' % SVG_NS, '%.4f%s' % (image_size[1] * ratio, unit))
    # an image anchored to a cell may be sized by its end cell
    for attr in ('end-cell-address', 'end-x', 'end-y'):
        frame.attrib.pop('{%s}%s' % (TABLE_NS, attr), None)


def _fill_frames(root, data, images, pictures):
    """Replace the image of frames of p_root named like a key of p_images,
       new pictures are added to p_pictures, remove frames named like a key
       of p_data having a None value.  Return True if p_root was changed."""
    changed = False
    for frame in list(root.iter('{%s}frame' % DRAW_NS)):
        name = frame.get('{%s}name' % DRAW_NS)
        if name in data and data[name] is None:
            _remove_element(frame)
            changed = True
        elif name in images:
            path = 'Pictures/{0}.png'.format(name)
            if path not in pictures:
                pictures[path] = _to_png(images[name].data)
            for image in frame.iter('{%s}image' % DRAW_NS):
                image.set('{%s}href' % XLINK_NS, path)
                if image.get('{%s}mime-type' % DRAW_NS):
                    image.set('{%s}mime-type' % DRAW_NS, 'image/png')
            _fit_frame(frame, pictures[path][1])
            changed = True
    return changed


def _add_manifest_entries(root, paths):
    """Add a PNG entry in manifest p_root for every p_paths not already in it."""
    full_path = '{%s}full-path' % MANIFEST_NS
    existing = [entry.get(full_path) for entry in root]
    for path in paths:
        if path not in existing:
            entry = etree.SubElement(root, '{%s}file-entry' % MANIFEST_NS)
            entry.set(full_path, path)
            entry.set('{%s}media-type' % MANIFEST_NS, 'image/png')


def prepare_template_annex(annex, data, images):
    """Return the data of the ODF (odt/ods) file of p_annex ready to be rendered :
       - raise if the file is too big or contains a DTD (expat used by appy
         does not protect against entities expansion);
       - images named like a key of p_images show that image, fitted in the
         image of the annex keeping its ratio;
       - images named like a key of p_data having a None value are removed."""
    odf_file = zipfile.ZipFile(BytesIO(annex.file.data))
    if sum(info.file_size for info in odf_file.infolist()) > TEMPLATE_ANNEX_MAX_SIZE:
        raise PloneMeetingError(WRONG_ANNEX_SIZE.format(annex.getId()))
    for filename in odf_file.namelist():
        if filename.endswith('.xml') and b'<!DOCTYPE' in odf_file.read(filename):
            raise PloneMeetingError(WRONG_ANNEX_DTD.format(annex.getId(), filename))
    if not images and None not in data.values():
        return annex.file.data

    xml_files = {}
    pictures = {}
    for filename in ODF_XML_FILES_WITH_IMAGES:
        if filename in odf_file.namelist():
            root = _parse_xml(odf_file, filename)
            if _fill_frames(root, data, images, pictures):
                xml_files[filename] = etree.tostring(root, xml_declaration=True, encoding='UTF-8')
    if pictures and ODF_MANIFEST in odf_file.namelist():
        root = _parse_xml(odf_file, ODF_MANIFEST)
        _add_manifest_entries(root, sorted(pictures))
        xml_files[ODF_MANIFEST] = etree.tostring(root, xml_declaration=True, encoding='UTF-8')

    result = BytesIO()
    result_file = zipfile.ZipFile(result, 'w', zipfile.ZIP_DEFLATED)
    for info in odf_file.infolist():
        if info.filename in pictures:
            content = pictures.pop(info.filename)[0]
        else:
            content = xml_files.get(info.filename) or odf_file.read(info.filename)
        # keep infos so "mimetype" stays the first file and is not compressed
        result_file.writestr(info, content)
    for path in sorted(pictures):
        result_file.writestr(path, pictures[path][0])
    result_file.close()
    return result.getvalue()
