# -*- coding: utf-8 -*-

from AccessControl import Unauthorized
from appy.pod.renderer import Renderer
from collective.iconifiedcategory.utils import calculate_category_id
from io import BytesIO
from lxml import etree
from PIL import Image
from plone.namedfile.file import NamedBlobFile
from plone.namedfile.file import NamedImage
from Products.PloneMeeting.config import PloneMeetingError
from Products.PloneMeeting.documentgenerator import annex_template
from Products.PloneMeeting.documentgenerator.annex_template import DRAW_NS
from Products.PloneMeeting.documentgenerator.annex_template import get_template_annex
from Products.PloneMeeting.documentgenerator.annex_template import get_template_annex_data
from Products.PloneMeeting.documentgenerator.annex_template import prepare_template_annex
from Products.PloneMeeting.documentgenerator.annex_template import SVG_NS
from Products.PloneMeeting.documentgenerator.annex_template import TemplateAnnexEvaluator
from Products.PloneMeeting.documentgenerator.annex_template import XLINK_NS
from Products.PloneMeeting.tests.PloneMeetingTestCase import PloneMeetingTestCase
from zope.event import notify
from zope.lifecycleevent import ObjectModifiedEvent

import os
import tempfile
import zipfile


class testAnnexTemplate(PloneMeetingTestCase):
    '''Tests the documentgenerator.annex_template module, POD templates
       using an annex as template, see ConfigurablePODTemplate.template_annex_type.'''

    def _signature(self):
        with open(os.path.join(os.path.dirname(__file__), 'dot.gif'), 'rb') as f:
            return NamedImage(f.read(), filename=u'dot.gif')

    def _frames(self, odf_file, filename='content.xml'):
        """Return the frames of p_filename of p_odf_file by name."""
        root = etree.fromstring(odf_file.read(filename))
        return dict((frame.get('{%s}name' % DRAW_NS), frame)
                    for frame in root.iter('{%s}frame' % DRAW_NS))

    def _image_href(self, frame):
        return frame.find('{%s}image' % DRAW_NS).get('{%s}href' % XLINK_NS)

    def test_pm_get_template_annex(self):
        """The template annex is the first annex of the template_annex_type (category or
           subcategory) the current user may see having the format of the POD template file."""
        cfg = self.meetingConfig
        pod_template, annex_type, item = self._setup_template_annex()
        self.changeUser('pmCreator1')
        self.assertIsNone(get_template_annex(item, pod_template))
        # annex of another type
        other_type_annex = self.addAnnex(item, annexFile=u'template_annex.ods')
        # annex of the type but in another format
        self.addAnnex(item, annexType='item-annex', annexFile=self.annexFileODT)
        self._clean_categorized_elements_cache()
        self.assertIsNone(get_template_annex(item, pod_template))
        # first annex of the type and format is used
        annex1 = self.addAnnex(item, annexType='item-annex', annexFile=u'template_annex.ods')
        annex2 = self.addAnnex(item, annexType='item-annex', annexFile=u'template_annex.ods')
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annex(item, pod_template), annex1)
        item.moveObjectsToTop([annex2.getId()])
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annex(item, pod_template), annex2)

        # a confidential annex the user may not see is not used
        self._setPowerObserverStates(states=(self._stateMappingFor('itemcreated'), ))
        item.update_local_roles()
        self._enable_annex_config(item)
        annex2.confidential = True
        notify(ObjectModifiedEvent(annex2))
        self.changeUser('powerobserver1')
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annex(item, pod_template), annex1)

        # template_annex_type may be a category, annexes of its subcategories
        # are used, or a subcategory
        financial_analysis = cfg.annexes_types.item_annexes.get('financial-analysis')
        subcategory = financial_analysis.get('financial-analysis-sub-annex')
        pod_template.template_annex_type = financial_analysis.UID()
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annex(item, pod_template), other_type_annex)
        pod_template.template_annex_type = subcategory.UID()
        self._clean_categorized_elements_cache()
        self.assertIsNone(get_template_annex(item, pod_template))
        self.changeUser('pmCreator1')
        other_type_annex.content_category = calculate_category_id(subcategory)
        notify(ObjectModifiedEvent(other_type_annex))
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annex(item, pod_template), other_type_annex)
        pod_template.template_annex_type = financial_analysis.UID()
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annex(item, pod_template), other_type_annex)

    def test_pm_get_template_annex_data(self):
        """template_annex_data_expr must return a dict of names not starting with "_",
           images are returned separately, other values must be texts or None."""
        pod_template, annex_type, item = self._setup_template_annex()
        self.changeUser('pmCreator1')
        person1 = self.portal.contacts.get('person1')
        person1.signature = self._signature()
        data, images = get_template_annex_data(item, pod_template)
        self.assertEqual(data, {'title': 'Item title', 'city': u'Charleroi', 'signature_2': None})
        self.assertEqual(images, {'signature_1': person1.signature})
        # empty expression
        pod_template.template_annex_data_expr = None
        self.assertEqual(get_template_annex_data(item, pod_template), ({}, {}))
        # wrong results
        for expr in (u"python: ['title']",
                     u"python: {'_title': u'Title'}",
                     u"python: {'1title': u'Title'}",
                     u"python: {'number': 1}",
                     u"python: {'titles': [u'Title']}",
                     u"python: {'infos': {'title': u'Title'}}",
                     u"python: {'item': context}",
                     u"python: {'signatures': [portal.contacts.person1.signature]}"):
            pod_template.template_annex_data_expr = expr
            self.assertRaises(PloneMeetingError, get_template_annex_data, item, pod_template)
        # errors in the expression are raised
        pod_template.template_annex_data_expr = u"python: context.unknown()"
        self.assertRaises(AttributeError, get_template_annex_data, item, pod_template)

        # usual names are available, "item" and "meeting" depending on the context
        pod_template.template_annex_data_expr = (
            u"python: {'item': item.Title(), 'cfg': cfg.getId(), 'template': pod_template.getId(), "
            u"'meeting': meeting and meeting.Title() or None}")
        self.assertEqual(
            get_template_annex_data(item, pod_template)[0],
            {'item': 'Item title', 'cfg': self.meetingConfig.getId(),
             'template': pod_template.getId(), 'meeting': None})
        self.changeUser('pmManager')
        meeting = self.create('Meeting')
        self.presentItem(item)
        self.assertEqual(get_template_annex_data(item, pod_template)[0]['meeting'], meeting.Title())
        pod_template.template_annex_data_expr = u"python: {'meeting': meeting.Title()}"
        self.assertEqual(get_template_annex_data(meeting, pod_template)[0], {'meeting': meeting.Title()})

    def test_pm_TemplateAnnexEvaluator(self):
        """Expressions of a template annex are evaluated with RestrictedPython and the
           only names available are the data, None, True and False, appy functions,
           builtins and the context given to the renderer are not available."""
        data = {'title': u'Item title', 'city': u'Charleroi'}
        evaluator = TemplateAnnexEvaluator(data)
        renderer = Renderer(
            os.path.join(os.path.dirname(__file__), 'template_annex.ods'),
            {'cfg': self.meetingConfig},
            tempfile.mktemp(suffix='.ods'),
            evaluator=evaluator)
        # the context built by appy for the template
        context = renderer.getCompleteContext({'cfg': self.meetingConfig})
        self.assertEqual(sorted(name for name in context if not name.startswith('_')),
                         ['city', 'title'])
        self.assertEqual(evaluator.run("title", context), u'Item title')
        self.assertEqual(evaluator.run("title.upper()", context), u'ITEM TITLE')
        self.assertTrue(evaluator.run("city is not None", context))
        for expr, error in (("cfg", NameError),
                            ("xhtml('<b>x</b>')", NameError),
                            ("document(at='/etc/hostname')", NameError),
                            ("pod(at='/etc/hostname')", NameError),
                            ("image(at='http://localhost')", NameError),
                            ("file('/etc/hostname')", NameError),
                            ("open('/etc/hostname')", NameError),
                            ("getattr(title, 'upper')", NameError),
                            ("len(title)", NameError),
                            ("range(3)", NameError),
                            ("title.__class__", SyntaxError),
                            ("'{0.__class__}'.format(title)", Unauthorized)):
            self.assertRaises(error, evaluator.run, expr, context)

    def test_pm_prepare_template_annex(self):
        """Images of the annex named like an image of the data show this image,
           images named like a data having a None value are removed, the annex
           is refused when it is too big or contains a DTD."""
        pod_template, annex_type, item = self._setup_template_annex()
        self.changeUser('pmCreator1')
        annex = self.addAnnex(item, annexType='item-annex', annexFile=u'template_annex.ods')
        # nothing to change
        self.assertEqual(prepare_template_annex(annex, {'title': u'Title'}, {}), annex.file.data)

        # the 3 images of the annex use the same picture
        original_data = annex.file.data
        original = zipfile.ZipFile(BytesIO(original_data))
        original_frames = self._frames(original)
        picture = self._image_href(original_frames['signature_1'])
        self.assertEqual(self._image_href(original_frames['signature_3']), picture)
        result = zipfile.ZipFile(BytesIO(prepare_template_annex(
            annex, {'title': u'Title', 'signature_2': None}, {'signature_1': self._signature()})))
        # still a valid ODF file
        self.assertEqual(result.infolist()[0].filename, 'mimetype')
        self.assertEqual(result.infolist()[0].compress_type, zipfile.ZIP_STORED)
        frames = self._frames(result)
        self.assertEqual(sorted(frames), ['signature_1', 'signature_3'])
        # signature_1 shows the signature, fitted in the 4cm x 2cm image keeping its ratio
        self.assertEqual(self._image_href(frames['signature_1']), 'Pictures/signature_1.png')
        self.assertEqual(frames['signature_1'].get('{%s}width' % SVG_NS), '2.0000cm')
        self.assertEqual(frames['signature_1'].get('{%s}height' % SVG_NS), '2.0000cm')
        self.assertEqual(Image.open(BytesIO(result.read('Pictures/signature_1.png'))).format, 'PNG')
        self.assertIn('Pictures/signature_1.png', result.read('META-INF/manifest.xml'))
        # signature_3 is not in the data, it is kept as is
        self.assertEqual(self._image_href(frames['signature_3']), picture)
        self.assertEqual(result.read(picture), original.read(picture))

        # an annex containing a DTD is refused
        content = original.read('content.xml').replace(
            '?>', '?><!DOCTYPE office:document-content [<!ENTITY a "a">]>', 1)
        with_dtd = BytesIO()
        with_dtd_file = zipfile.ZipFile(with_dtd, 'w')
        for info in original.infolist():
            with_dtd_file.writestr(
                info, content if info.filename == 'content.xml' else original.read(info.filename))
        with_dtd_file.close()
        annex.file = NamedBlobFile(with_dtd.getvalue(), filename=u'template_annex.ods')
        self.assertRaises(PloneMeetingError, prepare_template_annex, annex, {}, {})

        # a too big annex is refused
        annex.file = NamedBlobFile(original_data, filename=u'template_annex.ods')
        max_size = annex_template.TEMPLATE_ANNEX_MAX_SIZE
        annex_template.TEMPLATE_ANNEX_MAX_SIZE = 10
        try:
            self.assertRaises(PloneMeetingError, prepare_template_annex, annex, {}, {})
        finally:
            annex_template.TEMPLATE_ANNEX_MAX_SIZE = max_size


def test_suite():
    from unittest import makeSuite
    from unittest import TestSuite
    suite = TestSuite()
    suite.addTest(makeSuite(testAnnexTemplate, prefix='test_pm_'))
    return suite
