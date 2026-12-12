import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import chart


class ChartRegression(unittest.TestCase):
    def render(self, kind, csv, **options):
        tmp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / 'data.csv'
        self.svg = self.data.with_suffix('.svg')
        self.data.write_text(csv, encoding='utf8')
        self.spec = {'meta': {'title': 'Test'}, 'evidence': 'CSV',
                     'chart': {'type': kind, 'x': 'x', 'y': ['y'], **options}}
        svg, self.mapping = chart.compile_chart(self.spec, self.data)
        self.root = ET.fromstring(svg)
        return self.root.findall('.//*[@data-row]')

    def check(self):
        self.svg.write_text(ET.tostring(self.root, encoding='unicode'), encoding='utf-8')
        errors, _, facts = chart.check_chart(self.spec, self.svg, self.data)
        return errors, facts

    def test_source_precision(self):
        for kind in ('bar', 'grouped_bar', 'line'):
            with self.subTest(kind=kind):
                point, = self.render(kind, 'x,y\na,1.23456789012345678900\n')
                self.assertEqual(point.get('data-value'), '1.23456789012345678900')
                if kind != 'line':
                    self.assertEqual(point.find('{*}text').text, point.get('data-value'))
                self.assertFalse(self.check()[0])

    def test_bar_zero_baseline(self):
        for kind in ('bar', 'grouped_bar'):
            with self.subTest(kind=kind):
                points = self.render(kind, 'x,y\na,-2\nb,0\nc,2\n')
                neg, zero, pos = [p.find('{*}rect') for p in points]
                height = float(neg.get('height'))
                self.assertGreater(height, 0)
                self.assertEqual(float(zero.get('height')), 0)
                self.assertEqual(neg.get('y'), zero.get('y'))
                self.assertAlmostEqual(float(pos.get('y')) + height, float(neg.get('y')), places=2)
                self.assertEqual(pos.get('height'), neg.get('height'))
                self.assertEqual(self.check()[0], [])
                neg.set('y', str(float(neg.get('y')) + 1))
                self.assertTrue(self.check()[0])

    def test_all_negative_domain(self):
        self.render('bar', 'x,y\na,-4\nb,-3\n')
        errors, facts = self.check()
        self.assertEqual(errors, [])
        self.assertEqual(facts['y_range'], [-4, 0])
        self.assertEqual(self.root.find('.//*[@id="axis-zero"]').get('d').split()[0], 'M86')
        self.spec['chart']['y_max'] = -2
        errors, facts = self.check()
        self.assertEqual(facts['y_range'], [-4, 0])
        self.assertTrue(any('坐标域没有覆盖' in error for error in errors))

    def test_single_legend(self):
        self.render('line', 'x,y\na,1\n')
        for rect in self.root.findall('.//{*}rect'):
            self.assertGreaterEqual(float(rect.get('width')), 0)
        self.assertFalse(self.check()[0])

    def test_scatter_rows(self):
        for y in ('y', ['y']):
            with self.subTest(y=y):
                points = self.render('scatter', 'x,y\n1.234500,2.78900\n,3\n4,\n,\n', y=y,
                                     series_labels={'y': 'Series'})
                self.assertEqual([p.get('data-row') for p in points], ['2', '3', '4', '5'])
                self.assertEqual(points[0].get('data-x'), '1.234500')
                self.assertEqual(points[0].get('data-value'), '2.78900')
                self.assertEqual(points[1].get('data-value'), '3')
                self.assertEqual(points[1].get('data-x'), 'missing')
                self.assertEqual(points[2].get('data-value'), 'missing')
                self.assertEqual(points[2].get('data-x'), '4')
                self.assertEqual(points[3].get('data-value'), 'missing')
                self.assertEqual(points[3].get('data-x'), 'missing')
                for p in points[1:]:
                    self.assertEqual(p.get('data-missing'), 'true')
                    self.assertIsNone(p.find('{*}circle'))
                self.assertEqual(self.check()[0], [])
                points[0].set('data-x', '1.234501')
                self.assertTrue(self.check()[0])
