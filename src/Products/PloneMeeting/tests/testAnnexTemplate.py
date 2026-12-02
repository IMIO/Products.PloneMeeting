# -*- coding: utf-8 -*-

from AccessControl import Unauthorized
from appy.pod.renderer import Renderer
from collective.iconifiedcategory.utils import calculate_category_id
from io import BytesIO
from PIL import Image
from plone.namedfile.file import NamedBlobFile
from plone.namedfile.file import NamedImage
from Products.PloneMeeting.config import PloneMeetingError
from Products.PloneMeeting.documentgenerator import annex_template
from Products.PloneMeeting.documentgenerator.annex_template import check_template_annex
from Products.PloneMeeting.documentgenerator.annex_template import get_template_annex_data
from Products.PloneMeeting.documentgenerator.annex_template import get_template_annexes
from Products.PloneMeeting.documentgenerator.annex_template import TemplateAnnexEvaluator
from Products.PloneMeeting.documentgenerator.annex_template import TemplateAnnexImage
from Products.PloneMeeting.tests.PloneMeetingTestCase import PloneMeetingTestCase
from zope.event import notify
from zope.interface import Invalid
from zope.lifecycleevent import ObjectModifiedEvent

import os
import struct
import tempfile
import zipfile


class testAnnexTemplate(PloneMeetingTestCase):
    '''Tests the documentgenerator.annex_template module, POD templates
       using an annex as template, see ConfigurablePODTemplate.template_annex_type.'''

    def _signature(self):
        with open(os.path.join(os.path.dirname(__file__), 'dot.gif'), 'rb') as f:
            return NamedImage(f.read(), filename=u'dot.gif')

    def _odf_with(self, odf_data, files):
        """Return p_odf_data with p_files (filename: data) replaced or added."""
        files = dict(files)
        original = zipfile.ZipFile(BytesIO(odf_data))
        result = BytesIO()
        result_file = zipfile.ZipFile(result, 'w')
        for filename in original.namelist():
            result_file.writestr(filename, files.pop(filename, None) or original.read(filename))
        for filename, data in files.items():
            result_file.writestr(filename, data)
        result_file.close()
        return result.getvalue()

    def test_pm_get_template_annexes(self):
        """The template annexes are the annexes of the template_annex_type (category or
           subcategory) the current user may see that may be generated in every format of
           the POD template (pod_formats), an ODT for odt, doc, docx, rtf, an ODS for ods,
           csv, xls, xlsx, both for pdf, in their order."""
        cfg = self.meetingConfig
        pod_template, annex_type, item = self._setup_template_annex()
        self.changeUser('pmCreator1')
        self.assertEqual(get_template_annexes(item, pod_template), [])
        # annex of another type
        other_type_annex = self.addAnnex(item, annexFile=u'template_annex.ods')
        # annex of the type but in another format
        odt_annex = self.addAnnex(item, annexType='item-annex', annexFile=self.annexFileODT)
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [])
        # an ODT annex may be generated as PDF
        pod_template.pod_formats = ['pdf']
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [odt_annex])
        # but not in both ODT and ODS formats
        pod_template.pod_formats = ['odt', 'ods']
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [])
        pod_template.pod_formats = ['ods']
        # annexes of the type and format, in their order
        annex1 = self.addAnnex(item, annexType='item-annex', annexFile=u'template_annex.ods')
        annex2 = self.addAnnex(item, annexType='item-annex', annexFile=u'template_annex.ods')
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [annex1, annex2])
        item.moveObjectsToTop([annex2.getId()])
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [annex2, annex1])

        # a confidential annex the user may not see is not used
        self._setPowerObserverStates(states=(self._stateMappingFor('itemcreated'), ))
        item.update_local_roles()
        self._enable_annex_config(item)
        annex2.confidential = True
        notify(ObjectModifiedEvent(annex2))
        self.changeUser('powerobserver1')
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [annex1])

        # template_annex_type may be a category, annexes of its subcategories
        # are used, or a subcategory
        financial_analysis = cfg.annexes_types.item_annexes.get('financial-analysis')
        subcategory = financial_analysis.get('financial-analysis-sub-annex')
        pod_template.template_annex_type = financial_analysis.UID()
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [other_type_annex])
        pod_template.template_annex_type = subcategory.UID()
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [])
        self.changeUser('pmCreator1')
        other_type_annex.content_category = calculate_category_id(subcategory)
        notify(ObjectModifiedEvent(other_type_annex))
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [other_type_annex])
        pod_template.template_annex_type = financial_analysis.UID()
        self._clean_categorized_elements_cache()
        self.assertEqual(get_template_annexes(item, pod_template), [other_type_annex])

    def test_pm_get_template_annex_data(self):
        """template_annex_data_expr must return a dict of names not starting with "_",
           values must be texts, None or images, images are converted to PNG."""
        pod_template, annex_type, item = self._setup_template_annex()
        self.changeUser('pmCreator1')
        person1 = self.portal.contacts.get('person1')
        person1.signature = self._signature()
        data = get_template_annex_data(item, pod_template)
        signature = data.pop('signature_1')
        self.assertEqual(data, {'title': 'Item title', 'city': u'Charleroi', 'signature_2': None})
        self.assertIsInstance(signature, TemplateAnnexImage)
        self.assertEqual(Image.open(BytesIO(signature.data)).format, 'PNG')
        # empty expression, no data
        for expr in (None, u'', u'  '):
            pod_template.template_annex_data_expr = expr
            self.assertEqual(get_template_annex_data(item, pod_template), {})
        # wrong results, an empty result is not considered as no data
        for expr in (u"python: None",
                     u"python: False",
                     u"python: []",
                     u"python: ['title']",
                     u"python: {'_title': u'Title'}",
                     u"python: {'1title': u'Title'}",
                     u"python: {'document': u'Title'}",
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
            get_template_annex_data(item, pod_template),
            {'item': 'Item title', 'cfg': self.meetingConfig.getId(),
             'template': pod_template.getId(), 'meeting': None})
        self.changeUser('pmManager')
        meeting = self.create('Meeting')
        self.presentItem(item)
        self.assertEqual(get_template_annex_data(item, pod_template)['meeting'], meeting.Title())
        pod_template.template_annex_data_expr = u"python: {'meeting': meeting.Title()}"
        self.assertEqual(get_template_annex_data(meeting, pod_template), {'meeting': meeting.Title()})

    def test_pm_TemplateAnnexEvaluator(self):
        """Expressions of a template annex are evaluated with RestrictedPython and the
           only names available are the data, "document" (only to insert an image of
           the data), None, True and False, other appy functions, builtins and the
           context given to the renderer are not available."""
        data = {'title': u'Item title', 'city': u'Charleroi', 'signature': TemplateAnnexImage(self._signature().data)}
        evaluator = TemplateAnnexEvaluator(data)
        renderer = Renderer(
            os.path.join(os.path.dirname(__file__), 'template_annex.ods'),
            {'cfg': self.meetingConfig},
            tempfile.mktemp(suffix='.ods'),
            evaluator=evaluator)
        # the context built by appy for the template
        context = renderer.getCompleteContext({'cfg': self.meetingConfig})
        self.assertEqual(sorted(name for name in context if not name.startswith('_')),
                         ['city', 'document', 'signature', 'title'])
        self.assertEqual(evaluator.run("title", context), u'Item title')
        self.assertEqual(evaluator.run("title.upper()", context), u'ITEM TITLE')
        self.assertTrue(evaluator.run("city is not None", context))
        # no image, for example a person without signature
        self.assertEqual(evaluator.run("document(content=None)", context), '')
        for expr, error in (("cfg", NameError),
                            ("xhtml('<b>x</b>')", NameError),
                            ("document(at='/etc/hostname')", PloneMeetingError),
                            ("document(signature, '/etc/hostname')", TypeError),
                            ("document(content=signature, convertOptions='-write /tmp/x')", PloneMeetingError),
                            ("document(content=title, format='pdf')", PloneMeetingError),
                            # refused by Python 2 restricted execution mode
                            # before the Zope guard (Unauthorized on Python 3)
                            ("document.func_globals", (RuntimeError, Unauthorized)),
                            ("signature.data", Unauthorized),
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

    def test_pm_check_template_annex(self):
        """An annex is refused when it is too big, contains a file with an
           absolute path or a ".." component or contains a DTD."""
        pod_template, annex_type, item = self._setup_template_annex()
        self.changeUser('pmCreator1')
        annex = self.addAnnex(item, annexType='item-annex', annexFile=u'template_annex.ods')
        self.assertIsNone(check_template_annex(annex))

        # an annex containing a DTD is refused, whatever the encoding read by expat (used by appy)
        original_data = annex.file.data
        content = zipfile.ZipFile(BytesIO(original_data)).read('content.xml').decode('utf-8').replace(
            u'?>', u'?><!DOCTYPE office:document-content [<!ENTITY a "a">]>', 1)
        for encoding in ('utf-8', 'utf-16', 'utf-16-be'):
            encoded_content = content.replace(
                u'encoding="UTF-8"', u'encoding="{0}"'.format(encoding.upper()), 1).encode(encoding)
            annex.file = NamedBlobFile(
                self._odf_with(original_data, {'content.xml': encoded_content}), filename=u'template_annex.ods')
            self.assertRaises(PloneMeetingError, check_template_annex, annex)

        # an annex containing a file that would be unzipped outside the unzip folder is refused
        for wrong_path in ('../evil.txt', 'Pictures/../../evil.txt', '/tmp/evil.txt'):
            annex.file = NamedBlobFile(
                self._odf_with(original_data, {wrong_path: 'evil'}), filename=u'template_annex.ods')
            self.assertRaises(PloneMeetingError, check_template_annex, annex)

        # a too big annex is refused, the sizes declared in the zip are not trusted,
        # declare a size of 0 for a 100 KB file in the zip central directory
        lying_data = bytearray(self._odf_with(original_data, {'Pictures/big.png': b'\0' * 100000}))
        big_entry = lying_data.rfind(b'PK\x01\x02')
        lying_data[big_entry + 24:big_entry + 28] = struct.pack('<I', 0)
        lying_data = bytes(lying_data)
        declared_size = sum(info.file_size for info in zipfile.ZipFile(BytesIO(lying_data)).infolist())
        max_size = annex_template.TEMPLATE_ANNEX_MAX_SIZE
        try:
            # declared sizes
            annex.file = NamedBlobFile(original_data, filename=u'template_annex.ods')
            annex_template.TEMPLATE_ANNEX_MAX_SIZE = 10
            self.assertRaises(PloneMeetingError, check_template_annex, annex)
            # unzipped size
            annex.file = NamedBlobFile(lying_data, filename=u'template_annex.ods')
            annex_template.TEMPLATE_ANNEX_MAX_SIZE = declared_size + 10
            self.assertRaises(PloneMeetingError, check_template_annex, annex)
            annex_template.TEMPLATE_ANNEX_MAX_SIZE = declared_size + 100000
            self.assertIsNone(check_template_annex(annex))
        finally:
            annex_template.TEMPLATE_ANNEX_MAX_SIZE = max_size

    def test_pm_TemplateAnnexWithoutFile(self):
        """A POD template using a template_annex_type does not need an odt_file,
           unless it is reusable (validate_pod_file invariant of collective.documentgenerator
           is overridden), and it does not break when styles are updated."""
        pod_template, annex_type, item = self._setup_template_annex()
        self.assertIsNone(pod_template.odt_file)
        schema = pod_template.getTypeInfo().lookupSchema()
        self.assertIsNone(schema.validateInvariants(pod_template))
        pod_template.is_reusable = True
        self.assertRaises(Invalid, schema.validateInvariants, pod_template)
        pod_template.is_reusable = False
        pod_template.template_annex_type = None
        self.assertRaises(Invalid, schema.validateInvariants, pod_template)
        pod_template.template_annex_type = annex_type.UID()
        # a DashboardPODTemplate, without template_annex_type field, still needs a file
        dashboard_template = [template for template in self.meetingConfig.podtemplates.objectValues()
                              if template.portal_type == 'DashboardPODTemplate'][0]
        dashboard_schema = dashboard_template.getTypeInfo().lookupSchema()
        self.assertIsNone(dashboard_schema.validateInvariants(dashboard_template))
        dashboard_file = dashboard_template.odt_file
        dashboard_template.odt_file = None
        self.assertRaises(Invalid, dashboard_schema.validateInvariants, dashboard_template)
        dashboard_template.odt_file = dashboard_file

        # styles of a POD template without odt_file are not updated
        self.changeUser('admin')
        style_template = self.catalog(portal_type='StyleTemplate')[0].getObject()
        pod_template.style_template = [style_template.UID()]
        notify(ObjectModifiedEvent(pod_template))
        notify(ObjectModifiedEvent(style_template))
        self.assertIsNone(pod_template.odt_file)
        # the MeetingConfig view does not display a missing file
        self.request.set('pageName', 'doc')
        html = self.meetingConfig.restrictedTraverse('meetingconfig_view')()
        self.assertIn(pod_template.Title(), html)
        self.assertNotIn('NOT FOUND?', html)


def test_suite():
    from unittest import makeSuite
    from unittest import TestSuite
    suite = TestSuite()
    suite.addTest(makeSuite(testAnnexTemplate, prefix='test_pm_'))
    return suite
