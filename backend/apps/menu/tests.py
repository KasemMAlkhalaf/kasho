import os
import shutil
import tempfile
from io import BytesIO, StringIO

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from apps.menu.models import Item
from apps.restaurants.models import Restaurant

MEDIA = tempfile.mkdtemp(prefix='kasho-media-')


def png(w=2000, h=1500):
    buf = BytesIO()
    Image.new('RGBA', (w, h), (226, 86, 59, 200)).save(buf, 'PNG')
    return SimpleUploadedFile('photo.png', buf.getvalue(), content_type='image/png')


@override_settings(MEDIA_ROOT=MEDIA)
class ItemImageTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()
        call_command('seed_demo', stdout=StringIO())
        self.r = Restaurant.objects.get(name='مطعم الياسمين')
        self.item = Item.objects.get(restaurant=self.r, name='شيش طاووق')
        self.c = APIClient()
        token = self.c.post('/api/auth/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'}).data['token']
        self.c.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        self.url = f'/api/restaurants/{self.r.id}/items/{self.item.id}/image'

    def test_upload_is_shrunk_and_shown_in_the_menu(self):
        before = self.c.get(f'/api/restaurants/{self.r.id}/menu').data['version']
        r = self.c.post(self.url, {'image': png()}, format='multipart')
        self.assertEqual(r.status_code, 200, r.data)
        self.item.refresh_from_db()
        self.assertTrue(self.item.image.name.endswith('.jpg'))
        with Image.open(self.item.image.path) as img:
            self.assertEqual((img.format, img.size), ('JPEG', (800, 600)))
        menu = self.c.get(f'/api/restaurants/{self.r.id}/menu').data
        self.assertNotEqual(menu['version'], before)  # devices pick up the new photo
        items = {i['name']: i for c in menu['categories'] for i in c['items']}
        self.assertTrue(items['شيش طاووق']['image'].startswith('http://testserver/media/items/'))
        self.assertIsNone(items['كباب حلبي']['image'])
        self.assertEqual(self.client.get(items['شيش طاووق']['image'].replace('http://testserver', '')).status_code, 200)

    def test_new_photo_replaces_the_old_file_and_delete_removes_it(self):
        self.c.post(self.url, {'image': png()}, format='multipart')
        self.item.refresh_from_db()
        first = self.item.image.path
        self.c.post(self.url, {'image': png(300, 300)}, format='multipart')
        self.item.refresh_from_db()
        self.assertFalse(os.path.exists(first))
        second = self.item.image.path
        self.assertEqual(self.c.delete(self.url).status_code, 200)
        self.assertFalse(os.path.exists(second))
        self.item.refresh_from_db()
        self.assertFalse(self.item.image)

    def test_not_an_image_is_refused(self):
        r = self.c.post(self.url, {'image': SimpleUploadedFile('x.png', b'not an image')}, format='multipart')
        self.assertEqual(r.status_code, 400)
        self.assertIn('مو صورة', str(r.data))

    def test_dashboard_form_upload_and_item_delete_cleans_up(self):
        self.client.post('/dashboard/login', {'phone': '0933000000', 'password': 'kasho-demo-2026'})
        url = f'/dashboard/r/{self.r.id}/menu/items/{self.item.id}'
        r = self.client.post(url, {'name': self.item.name, 'category': self.item.category_id, 'price': '45000',
                                   'is_active': 'on', 'is_available': 'on', 'image': png()})
        self.assertEqual(r.status_code, 302)
        self.item.refresh_from_db()
        path = self.item.image.path
        self.assertTrue(os.path.exists(path))
        self.assertContains(self.client.get(f'/dashboard/r/{self.r.id}/menu'), self.item.image.url)
        self.item.delete()
        self.assertFalse(os.path.exists(path))
