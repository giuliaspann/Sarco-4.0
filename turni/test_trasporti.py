"""Trasporti, step 1 sul modello DOT (richiesta #58, 02/12/2026): anagrafiche, import dallo scadenziario e dal modello."""
from datetime import date, timedelta
from io import BytesIO

import openpyxl
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import trasporti as tr
from .models import (AutistaEsterno, ClienteTrasporti, Dipendente, LuogoTrasporti, MezzoTrasporto, Scadenza, Settimana, Turno)


def _scadenziario():
    """Un piccolo scadenziario con la stessa forma del file della Logistica."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'SCADENZE'
    ws.append(['TIPOLOGIA SCADENZA', 'DESCRIZIONE', 'COGNOME E NOME', 'DATA SCADENZA'])
    ws.append(['VISITA MEDICA', "IDONEITA' MANSIONE", 'RALLO GASPARE', date(2026, 10, 1)])
    ws.append(['VISITA MEDICA', "IDONEITA' MANSIONE", 'ROSSI MARIO', date(2026, 10, 1)])  # non è autista
    a = wb.create_sheet('ASSICURAZIONE MEZZI')
    a.append(['MEZZI TARGATI'])
    a.append(['Tipo di Mezzo', 'Modello/Costruttore', 'Targa', 'N° Polizza', 'Compagnia assicurazione', 'Scadenza contratto', 'Frazionamento', 'Scadenza quietanza'])
    a.append(['TRATTORE', 'VOLVO', 'GY056ST', None, None, None, None, date(2026, 12, 1)])
    a.append(['AUTOCARRO CON SISTEMA', 'IVECO CURSOR 430', 'FH042MV', '00078333654', 'HDI', '01/02/2027', 'SEMESTRALE', date(2027, 1, 20)])
    a.append(['CISTERNA', 'GENERAL SERVICE', 'XA905ZL', 'leasing', 'GROUPAMA', date(2026, 4, 1), 'ANNUALE', date(2027, 4, 1)])
    a.append(['AUTO', 'VOLVO AZIENDALE', 'GJ455YN', None, 'ITALIANA', None, None, date(2027, 3, 23)])
    a.append(['AUTOCARRO MUNITO DI GRU', 'IVECO 145 17 R', 'CL689NW', '00076824568', 'ALLIANZ', None, 'SEMESTRALE', 'dato in c/vendita'])
    r = wb.create_sheet('REVISIONE MEZZI')
    r.append(['MEZZI TARGATI'])
    r.append(['Tipo di Mezzo', 'Modello', 'Targa', 'Ultima revisione', 'Scadenza revisione'])
    r.append(['AUTOCARRO CON SISTEMA', '430', 'FH042MW', '01/12/2024', date(2026, 12, 1)])
    r.append(['RIMORCHIO CON SISTEMA', 'R20G1C SEA', 'XB225AF - (AB41899)', None, date(2027, 5, 1)])
    r.append(['AUTOCARRO', None, 'GE091JV', date(2026, 7, 1), date(2027, 7, 1)])
    r.append(['MEZZI NON TARGATI'])
    r.append(['Pala Meccanica Gommata', 'L90G', '3377'])
    t = wb.create_sheet('TASSE')
    t.append(['MEZZI TARGATI'])
    t.append(['Tipo di Mezzo', 'Modello/Costruttore', 'Targa', 'ULTIMO PAGAMENTO', 'Scadenza'])
    t.append(['AUTOCARRO CON SISTEMA', 'IVECO MAGIRUS 240 E 42', 'BT667NS-GE091JV', '01/02/2025', date(2027, 1, 1)])
    uscita = BytesIO()
    wb.save(uscita)
    return SimpleUploadedFile('scadenziario.xlsx', uscita.getvalue())


class Trasporti(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.operaio = User.objects.create_user('operaio', password='x')
        Dipendente.objects.create(nome='ROSSI MARIO', utente=cls.operaio)
        cls.rallo = Dipendente.objects.create(nome='RALLO GASPARE', mansione='AUTISTA')
        cls.giacalone = Dipendente.objects.create(nome='GIACALONE VINCENZO', mansione='OPERAIO,PALISTA')
        oggi = timezone.localdate()
        lunedi = oggi - timedelta(days=oggi.weekday())
        sett = Settimana.objects.create(lunedi=lunedi)
        Turno.objects.create(settimana=sett, dipendente=cls.giacalone, data=oggi, fascia='G', postazione='AUTISTA')

    def test_targhe_e_tipi(self):
        self.assertEqual(tr.targhe('XB225AF - (AB41899)'), ['XB225AF', 'AB41899'])
        self.assertEqual(tr.targhe('FH042MV'), ['FH042MW'])  # Giulia: la targa giusta è FH042MW
        self.assertEqual(tr.tipo_mezzo('SEMIRIMORCHIO (CISTERNA)'), MezzoTrasporto.Tipo.CISTERNA)
        self.assertEqual(tr.tipo_mezzo('FURGONE AUTOCARRO', 'VITO'), None)
        self.assertEqual(tr.tipo_mezzo('AUTO', 'BMW'), None)
        self.assertEqual(tr.tipo_mezzo('TRATTORE STRADALE VOLVO'), MezzoTrasporto.Tipo.TRATTORE)

    def test_autisti_dal_file_turni(self):
        """Autista per mansione o perché è in turno nell'area Trasporti (Giacalone ha mansione Operaio, Palista)."""
        nomi = [d.nome for d in tr.autisti_dipendenti()]
        self.assertEqual(nomi, ['GIACALONE VINCENZO', 'RALLO GASPARE'])

    def test_import_scadenziario(self):
        r = tr.importa_scadenziario(_scadenziario())
        targhe = set(MezzoTrasporto.objects.values_list('targa', flat=True))
        self.assertEqual(targhe, {'GY056ST', 'FH042MW', 'XA905ZL', 'CL689NW', 'XB225AF', 'GE091JV'})  # niente auto, niente pala
        fh = MezzoTrasporto.objects.get(targa='FH042MW')
        self.assertEqual((fh.revisione, fh.assicurazione, fh.compagnia), (date(2026, 12, 1), date(2027, 1, 20), 'HDI'))
        self.assertEqual(MezzoTrasporto.objects.get(targa='XA905ZL').portata_t, 30)
        ge = MezzoTrasporto.objects.get(targa='GE091JV')
        self.assertEqual(ge.tassa, date(2027, 1, 1))  # la riga «BT667NS-GE091JV» delle tasse è lo stesso mezzo
        self.assertIn('BT667NS', ge.note)
        self.assertFalse(MezzoTrasporto.objects.get(targa='CL689NW').attivo)  # in conto vendita
        self.assertEqual(r['visite'], 1)
        self.assertTrue(Scadenza.objects.filter(dipendente=self.rallo, tipo='VISITA', scade_il=date(2026, 10, 1)).exists())
        # la seconda volta aggiorna, non duplica
        tr.importa_scadenziario(_scadenziario())
        self.assertEqual(MezzoTrasporto.objects.count(), 6)
        self.assertEqual(Scadenza.objects.count(), 1)

    def test_modello_scaricato_e_ricaricato(self):
        tr.crea_esempi()
        MezzoTrasporto.objects.create(targa='XA876WK', tipo='VASCA')
        contenuto = tr.genera_modello()
        wb = openpyxl.load_workbook(BytesIO(contenuto))
        self.assertEqual(wb.sheetnames, ['Come si compila', 'Autisti esterni', 'Mezzi', 'Clienti', 'Luoghi'])
        ws = wb['Mezzi']
        self.assertEqual(ws['A2'].value, 'XA876WK')
        ws['E2'] = 32
        ws['F2'] = 'vetro grezzo'
        wb['Clienti'].append(['Nuovo cliente', 'Conto terzi', 'Rottami', '170405', 'a viaggio', '120,50', ''])
        wb['Autisti esterni'].append(['Mario Bianchi', 'Trasporti Bianchi srl', '3330000000', 'ab123cd', ''])
        wb['Luoghi'].append(['Porto di Trapani', 'Porto', 'Trapani', 38.0176, 12.5125, 300, '', '', ''])
        uscita = BytesIO()
        wb.save(uscita)
        esito, saltate = tr.importa_file(SimpleUploadedFile('compilato.xlsx', uscita.getvalue()))
        self.assertIn('Modello caricato', esito)
        self.assertEqual(saltate, [])
        vasca = MezzoTrasporto.objects.get(targa='XA876WK')
        self.assertEqual((vasca.portata_t, vasca.carica), (32, 'vetro grezzo'))
        c = ClienteTrasporti.objects.get(nome='Nuovo cliente')
        self.assertEqual((c.tipo, c.fatturazione, str(c.tariffa), c.codice_rifiuto), ('TERZI', 'VIAGGIO', '120.50', '170405'))
        self.assertEqual(AutistaEsterno.objects.get(nome='Mario Bianchi').targa_abituale, 'AB123CD')
        self.assertEqual(LuogoTrasporti.objects.get(nome='Porto di Trapani').raggio_m, 300)

    def test_xls_vecchio_spiega_cosa_fare(self):
        with self.assertRaisesMessage(ValueError, 'salvalo come .xlsx'):
            tr.importa_file(SimpleUploadedFile('SCADENZIARIO -2026.xls', b'vecchio'))

    def test_pagine(self):
        self.client.force_login(self.operaio)
        self.assertRedirects(self.client.get(reverse('turni:tr_driver')), reverse('turni:home'), fetch_redirect_response=False)
        self.client.force_login(self.ufficio)
        tr.importa_scadenziario(_scadenziario())
        tr.crea_esempi()
        for nome in ('tr_driver', 'tr_mezzi', 'tr_clienti', 'tr_luoghi', 'tr_importa'):
            self.assertEqual(self.client.get(reverse(f'turni:{nome}')).status_code, 200, nome)
        fh = MezzoTrasporto.objects.get(targa='FH042MW')
        r = self.client.get(reverse('turni:tr_mezzi') + f'?id={fh.pk}')
        self.assertContains(r, 'FH042MW')
        self.assertContains(r, 'Trasporti')
        r = self.client.get(reverse('turni:tr_driver') + f'?d={self.rallo.pk}')
        self.assertContains(r, 'Idoneità scaduta')
        r = self.client.get(reverse('turni:tr_modello'))
        self.assertEqual(r['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    def test_nuovo_mezzo_dal_modulo(self):
        self.client.force_login(self.ufficio)
        r = self.client.post(reverse('turni:tr_nuovo', args=['mezzo']), {'targa': 'xa 999 zz', 'tipo': 'VASCA', 'portata_t': '32', 'attivo': 'on'})
        m = MezzoTrasporto.objects.get(targa='XA999ZZ')
        self.assertRedirects(r, reverse('turni:tr_mezzi') + f'?id={m.pk}', fetch_redirect_response=False)
        r = self.client.post(reverse('turni:tr_modifica', args=['mezzo', m.pk]), {'targa': 'XA999ZZ', 'tipo': 'VASCA', 'carica': 'misto', 'attivo': 'on'})
        m.refresh_from_db()
        self.assertEqual(m.carica, 'misto')
