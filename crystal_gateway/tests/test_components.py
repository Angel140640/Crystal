import unittest
from crystal_gateway import Button, Select, SelectOption, View, TextInput, Modal, ComponentNotFound, ViewExpired, Interaction

class FakeREST:
    def __init__(self): self.calls=[]
    async def post(self,path,**kw): self.calls.append((path,kw)); return {}

class ComponentTests(unittest.IsolatedAsyncioTestCase):
    def test_button_payload(self):
        b=Button(label='Confirmar',custom_id='ok',style=3)
        self.assertEqual(b.to_payload(),{'type':2,'style':3,'disabled':False,'custom_id':'ok','label':'Confirmar'})
    def test_link_button(self):
        b=Button(label='Site',style=5,url='https://example.com')
        self.assertNotIn('custom_id',b.to_payload())
    def test_select_payload(self):
        s=Select(options=[SelectOption('A','a'),SelectOption('B','b')],custom_id='choice')
        self.assertEqual(s.to_payload()['options'][0]['value'],'a')
    def test_view_rows_and_limits(self):
        v=View()
        for n in range(6): v.add_item(Button(label=str(n),custom_id=f'b{n}'))
        rows=v.to_components()
        self.assertEqual([len(r['components']) for r in rows],[5,1])
    async def test_view_dispatch(self):
        v=View(); seen=[]; v.add_item(Button(label='Go',custom_id='go')); b=v.children[0]; b.callback=lambda i,item: seen.append(item.custom_id)
        i=type('I',(),{'data':{'custom_id':'go'}})()
        self.assertTrue(await v.dispatch(i)); self.assertEqual(seen,['go'])
    async def test_unknown_component(self):
        v=View(); v.add_item(Button(label='Go',custom_id='go'))
        with self.assertRaises(ComponentNotFound): await v.dispatch(type('I',(),{'data':{'custom_id':'bad'}})())
    async def test_expired_view(self):
        v=View(timeout=0); v.add_item(Button(label='Go',custom_id='go'))
        with self.assertRaises(ViewExpired): await v.dispatch(type('I',(),{'data':{'custom_id':'go'}})())
    def test_modal_payload(self):
        m=Modal(title='Dados',custom_id='form').add_item(TextInput(label='Nome',custom_id='name'))
        payload=m.to_payload()
        self.assertEqual(payload['custom_id'],'form'); self.assertEqual(payload['components'][0]['components'][0]['type'],4)
    async def test_modal_extracts_values(self):
        m=Modal(title='Dados').add_item(TextInput(label='Nome',custom_id='name'))
        i=type('I',(),{'data':{'components':[{'components':[{'custom_id':'name','value':'Crystal'}]}]}})()
        values=await m.dispatch(i); self.assertEqual(values,{'name':'Crystal'}); self.assertEqual(i.text_values,values)
    async def test_send_modal_callback(self):
        rest=FakeREST(); i=Interaction({'id':'1','application_id':'2','token':'t'},rest)
        m=Modal(title='Form').add_item(TextInput(label='Name'))
        await i.response.send_modal(m)
        self.assertEqual(rest.calls[0][1]['json']['type'],9)
    async def test_send_view_payload(self):
        rest=FakeREST(); i=Interaction({'id':'1','application_id':'2','token':'t'},rest)
        v=View(); v.add_item(Button(label='Ok',custom_id='ok'))
        await i.response.send_message('hello',view=v)
        self.assertEqual(rest.calls[0][1]['json']['data']['components'][0]['components'][0]['custom_id'],'ok')

if __name__=='__main__': unittest.main()
