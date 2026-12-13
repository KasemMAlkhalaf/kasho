from decimal import Decimal

from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.accounts.models import ApiToken, User
from apps.accounts.phone import normalize_phone
from apps.menu.models import Category, Item
from apps.restaurants.models import Branch, Device, Membership, Role


class Base(APITestCase):
    def setUp(self):
        cache.clear()  # throttling counters

    def login(self, phone='0933111111', password='Kasho-pass-2026'):
        r = self.client.post('/api/auth/login', {'phone': phone, 'password': password}, format='json')
        return r

    def auth(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def owner_with_restaurant(self, phone='0933111111', name='مطعم الياسمين'):
        User.objects.create_user(phone, 'Kasho-pass-2026', name='صاحب المطعم')
        token = self.login(phone).data['token']
        self.auth(token)
        r = self.client.post('/api/restaurants', {'name': name}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        return token, r.data['id']


class PhoneTests(APITestCase):
    def test_normalize(self):
        self.assertEqual(normalize_phone('0933 123 456'), '+963933123456')
        self.assertEqual(normalize_phone('٠٩٣٣١٢٣٤٥٦'), '+963933123456')
        self.assertEqual(normalize_phone('00963933123456'), '+963933123456')


class AuthTests(Base):
    def test_login_and_me(self):
        _, rid = self.owner_with_restaurant()
        r = self.client.get('/api/me')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['memberships'][0]['restaurant']['id'], rid)
        self.assertEqual(r.data['memberships'][0]['role'], 'owner')

    def test_wrong_password(self):
        User.objects.create_user('0933111111', 'Kasho-pass-2026', name='x')
        self.assertEqual(self.login(password='nope').status_code, 400)
        self.assertEqual(self.login(phone='not a phone').status_code, 400)

    def test_no_token(self):
        self.assertEqual(self.client.get('/api/me').status_code, 401)

    def test_logout_kills_token(self):
        self.owner_with_restaurant()
        self.assertEqual(self.client.post('/api/auth/logout').status_code, 204)
        self.assertEqual(self.client.get('/api/me').status_code, 401)

    def test_new_restaurant_has_branch_and_owner(self):
        _, rid = self.owner_with_restaurant()
        self.assertEqual(Branch.objects.filter(restaurant_id=rid).count(), 1)
        self.assertTrue(Membership.objects.filter(restaurant_id=rid, role=Role.OWNER).exists())


class DeviceAndPinTests(Base):
    def setUp(self):
        super().setUp()
        self.owner_token, self.rid = self.owner_with_restaurant()
        self.branch = Branch.objects.get(restaurant_id=self.rid)
        r = self.client.post(f'/api/restaurants/{self.rid}/devices',
                             {'name': 'كاشير 1', 'branch': self.branch.id}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.device_id = r.data['id']
        self.device_key = r.data['device_key']
        self.assertTrue(self.device_key.startswith('kd_'))
        r = self.client.post(f'/api/restaurants/{self.rid}/staff',
                             {'display_name': 'سامر', 'role': 'cashier', 'pin': '1234'}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.cashier_id = r.data['id']
        self.assertNotIn('pin', r.data)

    def pin_login(self, pin='1234', key=None):
        self.client.credentials()
        return self.client.post('/api/auth/pin', {'pin': pin}, format='json',
                                HTTP_X_DEVICE_KEY=key or self.device_key)

    def test_pin_login(self):
        r = self.pin_login()
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data['membership']['role'], 'cashier')
        self.auth(r.data['token'])
        self.assertEqual(self.client.get(f'/api/restaurants/{self.rid}/menu').status_code, 200)
        # A cashier reads the menu but cannot change it.
        r = self.client.post(f'/api/restaurants/{self.rid}/categories', {'name': 'x'}, format='json')
        self.assertEqual(r.status_code, 403)
        # A device PIN cannot open a new restaurant.
        self.assertEqual(self.client.post('/api/restaurants', {'name': 'x'}, format='json').status_code, 403)
        self.assertIsNotNone(Device.objects.get(pk=self.device_id).last_seen_at)

    def test_wrong_pin_and_unknown_device(self):
        self.assertEqual(self.pin_login('9999').status_code, 400)
        self.assertEqual(self.pin_login(key='kd_fake').status_code, 403)

    def test_duplicate_pin_rejected(self):
        r = self.client.post(f'/api/restaurants/{self.rid}/staff',
                             {'display_name': 'رامي', 'role': 'waiter', 'pin': '1234'}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('pin', r.data)

    def test_staff_without_pin_rejected(self):
        r = self.client.post(f'/api/restaurants/{self.rid}/staff',
                             {'display_name': 'رامي', 'role': 'waiter'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_deactivated_device_signs_out(self):
        token = self.pin_login().data['token']
        self.auth(self.owner_token)
        r = self.client.post(f'/api/restaurants/{self.rid}/devices/{self.device_id}/deactivate')
        self.assertEqual(r.status_code, 200)
        self.auth(token)
        self.assertEqual(self.client.get('/api/me').status_code, 401)
        self.assertEqual(self.pin_login().status_code, 403)

    def test_changing_pin_signs_out(self):
        token = self.pin_login().data['token']
        self.auth(self.owner_token)
        r = self.client.patch(f'/api/restaurants/{self.rid}/staff/{self.cashier_id}', {'pin': '5678'}, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.auth(token)
        self.assertEqual(self.client.get('/api/me').status_code, 401)
        self.assertEqual(self.pin_login('5678').status_code, 200)

    def test_branch_restricted_staff(self):
        self.auth(self.owner_token)
        other = self.client.post(f'/api/restaurants/{self.rid}/branches', {'name': 'فرع المزة'}, format='json').data
        self.client.patch(f'/api/restaurants/{self.rid}/staff/{self.cashier_id}',
                          {'branches': [other['id']]}, format='json')
        self.assertEqual(self.pin_login().status_code, 400)


class TenantIsolationTests(Base):
    def test_other_restaurant_is_invisible(self):
        token_a, rid_a = self.owner_with_restaurant('0933111111', 'مطعم أ')
        self.client.post(f'/api/restaurants/{rid_a}/categories', {'name': 'مشاوي'}, format='json')
        _, rid_b = self.owner_with_restaurant('0944222222', 'مطعم ب')
        for url in ['', '/menu', '/categories', '/staff', '/devices', '/branches']:
            self.assertEqual(self.client.get(f'/api/restaurants/{rid_a}{url}').status_code, 404, url)
        self.assertEqual(self.client.get(f'/api/restaurants/{rid_b}/categories').data, [])
        r = self.client.get('/api/restaurants')
        self.assertEqual([x['id'] for x in r.data], [rid_b])

    def test_cannot_use_other_restaurants_category(self):
        _, rid_a = self.owner_with_restaurant('0933111111', 'مطعم أ')
        cat_a = self.client.post(f'/api/restaurants/{rid_a}/categories', {'name': 'مشاوي'}, format='json').data['id']
        _, rid_b = self.owner_with_restaurant('0944222222', 'مطعم ب')
        r = self.client.post(f'/api/restaurants/{rid_b}/items',
                             {'name': 'شيش', 'price': '25000', 'category': cat_a}, format='json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('category', r.data)


class RoleTests(Base):
    def setUp(self):
        super().setUp()
        self.owner_token, self.rid = self.owner_with_restaurant()
        r = self.client.post(f'/api/restaurants/{self.rid}/staff', {
            'display_name': 'مدير الصالة', 'role': 'manager', 'phone': '0955333333', 'password': 'Manager-pass-26',
        }, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.manager_id = r.data['id']
        self.owner_mid = Membership.objects.get(restaurant_id=self.rid, role=Role.OWNER).id

    def test_manager_can_edit_menu_but_not_managers(self):
        self.auth(self.login('0955333333', 'Manager-pass-26').data['token'])
        r = self.client.post(f'/api/restaurants/{self.rid}/categories', {'name': 'مقبلات'}, format='json')
        self.assertEqual(r.status_code, 201)
        r = self.client.post(f'/api/restaurants/{self.rid}/staff', {
            'display_name': 'x', 'role': 'manager', 'phone': '0966444444', 'password': 'Another-pass-26',
        }, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f'/api/restaurants/{self.rid}/staff',
                             {'display_name': 'نادل', 'role': 'waiter', 'pin': '4321'}, format='json')
        self.assertEqual(r.status_code, 201)

    def test_last_owner_cannot_be_removed(self):
        r = self.client.patch(f'/api/restaurants/{self.rid}/staff/{self.owner_mid}', {'is_active': False}, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(f'/api/restaurants/{self.rid}/staff/{self.owner_mid}', {'role': 'manager'}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_staff_cannot_be_deleted(self):
        r = self.client.delete(f'/api/restaurants/{self.rid}/staff/{self.manager_id}')
        self.assertEqual(r.status_code, 405)


class MenuTests(Base):
    def setUp(self):
        super().setUp()
        _, self.rid = self.owner_with_restaurant()
        self.base = f'/api/restaurants/{self.rid}'

    def test_full_menu(self):
        cat = self.client.post(f'{self.base}/categories', {'name': 'مشروبات'}, format='json').data['id']
        group = self.client.post(f'{self.base}/modifier-groups', {
            'name': 'إضافات', 'min_select': 0, 'max_select': 2,
            'modifiers': [{'name': 'حليب', 'price': '2000'}, {'name': 'كراميل', 'price': '3000'}],
        }, format='json')
        self.assertEqual(group.status_code, 201, group.data)
        r = self.client.post(f'{self.base}/items', {
            'name': 'قهوة', 'price': '8000', 'category': cat, 'modifier_groups': [group.data['id']],
            'sizes': [{'name': 'صغير', 'price': '8000'}, {'name': 'كبير', 'price': '12000'}],
        }, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        item_id = r.data['id']

        menu = self.client.get(f'{self.base}/menu').data
        self.assertIsNotNone(menu['version'])
        item = menu['categories'][0]['items'][0]
        self.assertEqual([s['name'] for s in item['sizes']], ['صغير', 'كبير'])
        self.assertEqual(len(menu['modifier_groups'][0]['modifiers']), 2)

        # Replace sizes; edit, add and drop modifiers.
        self.client.patch(f'{self.base}/items/{item_id}', {'sizes': [{'name': 'وسط', 'price': '10000'}]}, format='json')
        self.assertEqual(Item.objects.get(pk=item_id).sizes.count(), 1)
        keep = group.data['modifiers'][0]['id']
        r = self.client.patch(f'{self.base}/modifier-groups/{group.data["id"]}', {
            'modifiers': [{'id': keep, 'name': 'حليب شوفان', 'price': '2500'}, {'name': 'فانيلا', 'price': '3000'}],
        }, format='json')
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual([m['name'] for m in r.data['modifiers']], ['حليب شوفان', 'فانيلا'])
        self.assertEqual(r.data['modifiers'][0]['id'], keep)
        self.assertEqual(Decimal(r.data['modifiers'][0]['price']), Decimal('2500'))

    def test_hidden_items_not_in_menu(self):
        cat = self.client.post(f'{self.base}/categories', {'name': 'حلويات'}, format='json').data['id']
        self.client.post(f'{self.base}/items', {'name': 'كنافة', 'price': '15000', 'category': cat,
                                                'is_active': False}, format='json')
        self.assertEqual(self.client.get(f'{self.base}/menu').data['categories'][0]['items'], [])

    def test_bad_input(self):
        cat = self.client.post(f'{self.base}/categories', {'name': 'x'}, format='json').data['id']
        r = self.client.post(f'{self.base}/items', {'name': 'y', 'price': '-1', 'category': cat}, format='json')
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f'{self.base}/modifier-groups', {'name': 'z', 'min_select': 3, 'max_select': 1},
                             format='json')
        self.assertEqual(r.status_code, 400)

    def test_category_with_items_cannot_be_deleted(self):
        cat = self.client.post(f'{self.base}/categories', {'name': 'x'}, format='json').data['id']
        self.client.post(f'{self.base}/items', {'name': 'y', 'price': '1000', 'category': cat}, format='json')
        self.assertEqual(self.client.delete(f'{self.base}/categories/{cat}').status_code, 400)
        self.assertTrue(Category.objects.filter(pk=cat).exists())


class TokenModelTests(APITestCase):
    def test_only_hash_stored(self):
        u = User.objects.create_user('0933111111', 'Kasho-pass-2026', name='x')
        token, secret = ApiToken.issue(user=u)
        self.assertNotEqual(token.key_hash, secret)
        self.assertEqual(ApiToken.find(secret), token)


class SizeIdsTests(Base):
    def test_editing_sizes_keeps_ids(self):
        _, rid = self.owner_with_restaurant()
        base = f'/api/restaurants/{rid}'
        cat = self.client.post(f'{base}/categories', {'name': 'x'}, format='json').data['id']
        item = self.client.post(f'{base}/items', {'name': 'عصير', 'price': '1', 'category': cat, 'sizes': [
            {'name': 'وسط', 'price': '10000'}, {'name': 'كبير', 'price': '14000'}]}, format='json').data
        ids = {s['name']: s['id'] for s in item['sizes']}
        r = self.client.patch(f'{base}/items/{item["id"]}', {'sizes': [
            {'name': 'وسط', 'price': '11000'}, {'name': 'عائلي', 'price': '20000'}]}, format='json')
        new = {s['name']: s['id'] for s in r.data['sizes']}
        self.assertEqual(new['وسط'], ids['وسط'])
        self.assertNotIn('كبير', new)
