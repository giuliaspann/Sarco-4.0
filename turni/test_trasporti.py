"""Trasporti, step 1 sul modello DOT (richiesta #58, 02/12/2026): anagrafiche, import dallo scadenziario e dal modello."""
from datetime import date, time, timedelta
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
        wb['Autisti esterni'].append(['Mario Bianchi', 'Trasporti Bianchi srl', '3330000000', 'm@bianchi.it', 'Email', 'ab123cd', ''])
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
        e = AutistaEsterno.objects.get(nome='Mario Bianchi')
        self.assertEqual((e.targa_abituale, e.email, e.canale), ('AB123CD', 'm@bianchi.it', 'EMAIL'))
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


class Pianificazione(TestCase):
    """Step 2 (richiesta #59): servizi, invio nell'app agli interni, messaggio pronto per gli esterni."""

    @classmethod
    def setUpTestData(cls):
        from .models import Notifica, Servizio  # noqa: F401
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.u_autista = User.objects.create_user('rallo', password='x')
        cls.autista = Dipendente.objects.create(nome='RALLO GASPARE', mansione='AUTISTA', utente=cls.u_autista)
        cls.esterno = AutistaEsterno.objects.create(nome='Mario Bianchi', ditta='Trasporti Bianchi srl', telefono='333 1234567', email='m@bianchi.it')
        cls.carico = LuogoTrasporti.objects.create(nome='Cantine Fina', tipo='CARICO')
        cls.scarico = LuogoTrasporti.objects.create(nome='Sicilfert', tipo='DEST')
        cls.giorno = timezone.localdate() + timedelta(days=1)
        cls.mezzo_ok = MezzoTrasporto.objects.create(targa='GY056ST', tipo='TRATTORE', revisione=cls.giorno + timedelta(days=100))
        cls.mezzo_ko = MezzoTrasporto.objects.create(targa='FH042MW', tipo='AUTOCARRO', revisione=cls.giorno - timedelta(days=1))

    def _servizio(self, **k):
        from .models import Servizio
        dati = dict(data=self.giorno, carico=self.carico, scarico=self.scarico, cosa='fanghi', mezzo=self.mezzo_ok)
        dati.update(k)
        return Servizio.objects.create(**dati)

    def test_mezzo_scaduto_blocca_l_invio(self):
        s = self._servizio(autista=self.autista, mezzo=self.mezzo_ko)
        self.assertIn('FH042MW: revisione scaduta', '; '.join(tr.problemi_invio(s)))
        autisti, inviati, saltati = tr.invia_interni(self.giorno, self.ufficio)
        self.assertEqual((autisti, inviati), (0, 0))
        self.assertTrue(saltati)

    def test_interni_ricevono_la_notifica_nell_app(self):
        from .models import Notifica
        s = self._servizio(autista=self.autista)
        self.assertEqual(tr.invia_interni(self.giorno, self.ufficio)[:2], (1, 1))
        s.refresh_from_db()
        self.assertEqual(s.inviato_con, 'APP')
        n = Notifica.objects.get(utente=self.u_autista)
        self.assertTrue(n.titolo.startswith('Programma di'))
        self.assertEqual(tr.invia_interni(self.giorno, self.ufficio)[1], 0)  # già inviato: non manda due volte

    def test_messaggio_per_gli_esterni(self):
        s = self._servizio(autista_esterno=self.esterno, ora_carico=time(7, 0), quantita_t=28)
        testo = tr.messaggio([s], str(self.esterno))
        self.assertIn('Sarco · programma di', testo)
        self.assertIn('1) 07:00 carico · Cantine Fina · fanghi 28 t', testo)
        self.assertIn('Per conferma rispondere OK.', testo)
        self.assertTrue(tr.link_whatsapp('333 1234567', testo).startswith('https://wa.me/393331234567?text='))
        self.assertTrue(tr.link_email('m@bianchi.it', 'Oggetto', testo).startswith('mailto:m@bianchi.it?subject=Oggetto'))

    def test_pagine_e_modulo(self):
        from .models import Servizio
        self.client.force_login(self.ufficio)
        g = f'{self.giorno:%Y-%m-%d}'
        self.assertEqual(self.client.get(reverse('turni:tr_pianificazione') + f'?giorno={g}').status_code, 200)
        r = self.client.post(reverse('turni:tr_servizio_nuovo'), {'data': g, 'carico': self.carico.pk, 'scarico': self.scarico.pk,
                                                                   'mezzo': self.mezzo_ko.pk, 'autista': self.autista.pk, 'azione': 'invia'})
        self.assertContains(r, 'Non si può inviare')  # revisione scaduta: resta sul modulo
        self.assertFalse(Servizio.objects.exists())
        r = self.client.post(reverse('turni:tr_servizio_nuovo'), {'data': g, 'carico': self.carico.pk, 'scarico': self.scarico.pk,
                                                                   'mezzo': self.mezzo_ok.pk, 'autista_esterno': self.esterno.pk, 'azione': 'invia'})
        self.assertRedirects(r, reverse('turni:tr_invio') + f'?giorno={g}', fetch_redirect_response=False)
        r = self.client.get(reverse('turni:tr_invio') + f'?giorno={g}')
        self.assertContains(r, 'Copia il messaggio')
        self.assertContains(r, 'wa.me/393331234567')
        self.client.post(reverse('turni:tr_invio') + f'?giorno={g}', {'azione': 'segna', 'esterno': self.esterno.pk, 'canale': 'WHATSAPP'})
        self.assertEqual(Servizio.objects.get().inviato_con, 'WHATSAPP')
        r = self.client.post(reverse('turni:tr_servizio_nuovo'), {'data': g, 'autista': self.autista.pk, 'autista_esterno': self.esterno.pk, 'azione': 'salva'})
        self.assertContains(r, 'Scegli un solo autista')


class Dashboard(TestCase):
    """Step 3 (richiesta #60): elenco dei servizi di oggi, filtri per fase e mappa vera."""

    @classmethod
    def setUpTestData(cls):
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.autista = Dipendente.objects.create(nome='RALLO GASPARE', mansione='AUTISTA')
        cls.marsala = LuogoTrasporti.objects.create(nome='Sarco · Marsala', tipo='SEDE')
        cls.palermo = LuogoTrasporti.objects.create(nome='Porto di Palermo', tipo='PORTO', latitudine='38.13', longitudine='13.36')
        cls.ignoto = LuogoTrasporti.objects.create(nome='Posto nuovo', tipo='CARICO')

    def test_proiezione_come_il_disegno(self):
        from . import mappa_trasporti as mt
        self.assertEqual(tuple(round(v) for v in mt.proietta(37.799, 12.437)), (373, 777))  # Marsala
        self.assertEqual(tuple(round(v) for v in mt.proietta(41.117, 16.871)), (636, 522))  # Bari
        self.assertEqual(mt.posizione(self.marsala), mt.proietta(37.799, 12.437))  # dal nome
        self.assertIsNone(mt.posizione(self.ignoto))

    def test_fasi_dagli_orari(self):
        from datetime import datetime
        from .models import Servizio
        from .views_trasporti import fase_e_posizione
        oggi = timezone.localdate()
        s = Servizio(data=oggi, ora_carico=time(8, 0), ora_scarico=time(11, 0))
        def alle(h, m):
            return timezone.make_aware(datetime.combine(oggi, time(h, m)))
        self.assertEqual(fase_e_posizione(s, alle(7, 0))[0], 'posizionamento')
        self.assertEqual(fase_e_posizione(s, alle(8, 10))[0], 'carico')
        chiave, _, pos = fase_e_posizione(s, alle(9, 45))
        self.assertEqual(chiave, 'transito')
        self.assertTrue(0.3 < pos < 0.7)
        self.assertEqual(fase_e_posizione(s, alle(11, 10))[0], 'scarico')

    def test_pagina(self):
        from .models import Servizio
        oggi = timezone.localdate()
        Servizio.objects.create(data=oggi, carico=self.marsala, scarico=self.palermo, autista=self.autista, stato='PROBLEMA')
        Servizio.objects.create(data=oggi, carico=self.ignoto, scarico=self.palermo, autista=self.autista)
        self.client.force_login(self.ufficio)
        r = self.client.get(reverse('turni:tr_dashboard'))
        self.assertContains(r, 'Tutti i mezzi')
        self.assertContains(r, '<svg class="trd-svg"')
        self.assertContains(r, 'Senza posizione sulla mappa: Posto nuovo')
        r = self.client.get(reverse('turni:tr_dashboard') + '?f=problemi&vista=sicilia')
        self.assertContains(r, 'viewBox="305 722 276 168"')
        self.assertEqual(len(r.context['elenco']), 1)
        self.assertEqual(self.client.get(reverse('turni:tr_home')).status_code, 200)


class Dettaglio(TestCase):
    """Step 4 (richiesta #61): dettaglio del servizio a destra della Dashboard e Intervieni."""

    @classmethod
    def setUpTestData(cls):
        from .models import Servizio
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.logistica = User.objects.create_user('logistica', password='x')
        Dipendente.objects.create(nome='BIANCHI LUCA', utente=cls.logistica, ruolo_app='RESP_TURNI', resp_logistica=True)
        cls.u_autista = User.objects.create_user('autista', password='x')
        cls.autista = Dipendente.objects.create(nome='RALLO GASPARE', mansione='AUTISTA', utente=cls.u_autista)
        cls.cliente = ClienteTrasporti.objects.create(nome='Sicilfert', email='logistica@sicilfert.example')
        cls.carico = LuogoTrasporti.objects.create(nome='Cantine Fina', tipo='CARICO')
        cls.scarico = LuogoTrasporti.objects.create(nome='Sicilfert', tipo='DEST')
        cls.s = Servizio.objects.create(data=timezone.localdate(), cliente=cls.cliente, carico=cls.carico, scarico=cls.scarico, autista=cls.autista,
                                        ora_carico=time(7, 0), ora_scarico=time(9, 30), quantita_t=28, stato='PROBLEMA')

    def setUp(self):
        self.client.force_login(self.ufficio)

    def _intervieni(self, **dati):
        return self.client.post(reverse('turni:tr_intervieni', args=[self.s.pk]), dati)

    def test_pannello(self):
        r = self.client.get(reverse('turni:tr_dashboard') + f'?s={self.s.pk}')
        self.assertContains(r, 'trd-dettaglio')
        self.assertContains(r, 'Cronologia')
        self.assertContains(r, 'Scarico a Sicilfert')
        self.assertContains(r, 'Segnala ritardo')
        self.assertContains(r, 'id="ritardo"')
        self.assertNotContains(r, 'http-equiv="refresh"')  # con il dettaglio aperto non si ricarica
        r = self.client.get(reverse('turni:tr_dashboard'))
        self.assertContains(r, 'http-equiv="refresh"')
        self.assertNotContains(r, 'trd-dettaglio')

    def test_segnala_ritardo(self):
        from .models import Notifica
        r = self._intervieni(azione='ritardo', minuti='30', motivo='Traffico', avvisa=['cliente', 'logistica', 'autista'], torna=f'?s={self.s.pk}')
        self.assertRedirects(r, reverse('turni:tr_dashboard') + f'?s={self.s.pk}', fetch_redirect_response=False)
        self.s.refresh_from_db()
        self.assertEqual((self.s.stato, self.s.ritardo_min), ('IN_RITARDO', 30))
        self.assertEqual(self.s.scarico_stimato, time(10, 0))
        e = self.s.eventi.get(tipo='RITARDO')
        self.assertIn('Ritardo di circa 30 minuti (traffico)', e.testo)
        self.assertIn('Arrivo previsto allo scarico: 10:00 invece di 09:30.', e.messaggio)
        self.assertIn('28 t', e.messaggio)
        self.assertTrue(Notifica.objects.filter(utente=self.logistica).exists())
        self.assertTrue(Notifica.objects.filter(utente=self.u_autista).exists())
        r = self.client.get(reverse('turni:tr_dashboard') + f'?s={self.s.pk}')
        self.assertContains(r, 'Messaggio pronto da mandare')
        self.assertContains(r, 'mailto:logistica@sicilfert.example')
        self.assertContains(r, 'stima ora 10:00')

    def test_ritardo_altro_e_senza_minuti(self):
        self._intervieni(azione='ritardo', minuti='', motivo='Traffico')
        self.s.refresh_from_db()
        self.assertEqual(self.s.stato, 'PROBLEMA')
        self._intervieni(azione='ritardo', minuti='altro', minuti_altro='90', motivo='Altro', motivo_altro='Pesa ferma')
        self.s.refresh_from_db()
        self.assertEqual(self.s.ritardo_min, 90)
        self.assertIn('1 ora e 30 minuti (pesa ferma)', self.s.eventi.get(tipo='RITARDO').testo)

    def test_scrivi_e_concludi(self):
        from .models import Notifica
        self._intervieni(azione='scrivi', testo='Allo scarico chiedi di Mario')
        self.assertTrue(Notifica.objects.filter(utente=self.u_autista).exists())
        self.assertTrue(self.s.eventi.filter(tipo='MESSAGGIO').exists())
        self._intervieni(azione='concluso')
        self.s.refresh_from_db()
        self.assertEqual(self.s.stato, 'CONCLUSO')
        r = self.client.get(reverse('turni:tr_dashboard') + f'?s={self.s.pk}')
        self.assertNotContains(r, 'Segnala ritardo')
        self.assertNotContains(r, 'Scarico a Sicilfert</b>')  # concluso: niente tappe ancora da fare

    def test_esterno_messaggio_pronto(self):
        ae = AutistaEsterno.objects.create(nome='Mario', ditta='Trasporti Bianchi', telefono='333 1234567')
        self.s.autista, self.s.autista_esterno = None, ae
        self.s.save()
        self._intervieni(azione='scrivi', testo='Cancello 2')
        r = self.client.get(reverse('turni:tr_dashboard') + f'?s={self.s.pk}')
        self.assertContains(r, 'tel:333 1234567')
        self.assertContains(r, 'https://wa.me/393331234567')

    def test_documento(self):
        import shutil, tempfile
        cartella = tempfile.mkdtemp()
        try:
            with self.settings(MEDIA_ROOT=cartella):
                f = SimpleUploadedFile('fir.pdf', b'%PDF-1.4 prova', content_type='application/pdf')
                self.client.post(reverse('turni:tr_intervieni', args=[self.s.pk]), {'azione': 'documento', 'tipo': 'FIR', 'file': f})
                d = self.s.documenti.get()
                self.assertEqual(d.tipo, 'FIR')
                r = self.client.get(reverse('turni:tr_documento', args=[d.pk]))
                self.assertEqual(r.status_code, 200)
                self.assertEqual(b''.join(r.streaming_content), b'%PDF-1.4 prova')
                r.close()
                self.client.force_login(self.u_autista)  # chi non è dell'ufficio non lo apre
                self.assertEqual(self.client.get(reverse('turni:tr_documento', args=[d.pk])).status_code, 302)
        finally:
            shutil.rmtree(cartella, ignore_errors=True)


class Gps(TestCase):
    """Step 6 (richiesta #63): posizioni dei mezzi, arrivo stimato, «In ritardo», «Mezzo fermo», «In nave»."""

    @classmethod
    def setUpTestData(cls):
        from .models import Servizio
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.logistica = User.objects.create_user('logistica', password='x')
        Dipendente.objects.create(nome='BIANCHI LUCA', utente=cls.logistica, resp_logistica=True)
        cls.mezzo = MezzoTrasporto.objects.create(targa='FH042MW', tipo='AUTOCARRO', codice_gps='TR-77')
        # Marsala → Palermo (circa 100 km in linea d'aria)
        cls.marsala = LuogoTrasporti.objects.create(nome='Sarco · Marsala', tipo='SEDE', latitudine='37.799', longitudine='12.437')
        cls.palermo = LuogoTrasporti.objects.create(nome='Porto di Palermo', tipo='PORTO', latitudine='38.13', longitudine='13.36')
        cls.Servizio = Servizio

    def _servizio(self, **k):
        from datetime import datetime
        adesso = timezone.localtime()
        dati = dict(data=adesso.date(), carico=self.marsala, scarico=self.palermo, mezzo=self.mezzo,
                    ora_carico=(adesso - timedelta(hours=1)).time(), ora_scarico=(adesso + timedelta(hours=1)).time(), stato='PROGRAMMATO')
        dati.update(k)
        return self.Servizio.objects.create(**dati)

    def test_distanza(self):
        from . import gps
        self.assertAlmostEqual(gps.distanza_km(37.799, 12.437, 38.13, 13.36), 88, delta=3)

    def test_in_orario_e_ritardo(self):
        from . import gps
        from datetime import datetime
        if timezone.localtime().hour < 2 or timezone.localtime().hour >= 22:
            self.skipTest('vicino alla mezzanotte gli orari passano al giorno dopo')
        s = self._servizio()
        # vicino a Palermo: arriva in tempo
        gps.registra_posizione(self.mezzo, 38.05, 13.2)
        s.refresh_from_db()
        self.assertEqual(s.stato, 'IN_ORARIO')
        # di nuovo a Marsala, lontano: con 1 ora a disposizione non ce la fa
        s.ora_scarico = (timezone.localtime() + timedelta(minutes=20)).time()
        s.save()
        gps.registra_posizione(self.mezzo, 37.85, 12.5)
        s.refresh_from_db()
        self.assertEqual(s.stato, 'IN_RITARDO')
        self.assertGreater(s.ritardo_min, 10)
        self.assertTrue(s.eventi.filter(tipo='RITARDO', testo__startswith='GPS · arrivo stimato').exists())

    def test_mezzo_fermo(self):
        from . import gps
        from .models import Notifica
        if timezone.localtime().hour < 2 or timezone.localtime().hour >= 22:
            self.skipTest('vicino alla mezzanotte gli orari passano al giorno dopo')
        s = self._servizio(stato='IN_ORARIO', ora_scarico=None)
        adesso = timezone.now()
        for minuti in (20, 12, 5, 0):  # sempre lì, a metà strada, per 20 minuti
            gps.registra_posizione(self.mezzo, 37.95, 12.9, quando=adesso - timedelta(minutes=minuti))
        s.refresh_from_db()
        self.assertEqual(s.stato, 'PROBLEMA')
        self.assertEqual(s.eventi.filter(tipo='PROBLEMA').count(), 1)
        self.assertTrue(Notifica.objects.filter(utente=self.logistica).exists())
        gps.registra_posizione(self.mezzo, 37.95, 12.9)  # ancora fermo: niente secondo avviso
        self.assertEqual(s.eventi.filter(tipo='PROBLEMA').count(), 1)

    def test_fermo_al_carico_non_e_problema(self):
        from . import gps
        if timezone.localtime().hour < 2 or timezone.localtime().hour >= 22:
            self.skipTest('vicino alla mezzanotte gli orari passano al giorno dopo')
        s = self._servizio(stato='IN_ORARIO', ora_scarico=None)
        adesso = timezone.now()
        for minuti in (40, 20, 0):
            gps.registra_posizione(self.mezzo, 37.7992, 12.4372, quando=adesso - timedelta(minutes=minuti))
        s.refresh_from_db()
        self.assertEqual(s.stato, 'IN_ORARIO')

    def test_in_nave(self):
        from . import gps
        s = self._servizio(stato='IN_ORARIO', imbarco_il=timezone.now() - timedelta(hours=2), sbarco_il=timezone.now() + timedelta(hours=8),
                           ora_scarico=None)
        gps.registra_posizione(self.mezzo, 38.6, 13.9, quando=timezone.now() - timedelta(hours=3))
        self.assertTrue(gps.situazione(s, timezone.now())['nave'])
        self.client.force_login(self.ufficio)
        r = self.client.get(reverse('turni:tr_dashboard'))
        self.assertContains(r, 'In nave')
        self.assertContains(r, 'sbarco previsto')
        s.refresh_from_db()
        self.assertEqual(s.stato, 'IN_ORARIO')  # in nave il silenzio del GPS non è un problema

    def test_indirizzo_posizioni(self):
        import json
        from .models import PosizioneMezzo
        url = reverse('turni:tr_ricevi_posizione')
        dati = json.dumps([{'mezzo': 'tr-77', 'lat': 37.9, 'lon': 12.6, 'velocita': 54},
                           {'mezzo': 'XX000XX', 'lat': 37.9, 'lon': 12.6}, {'mezzo': 'FH042MW', 'lat': 'a'}])
        self.assertEqual(self.client.post(url, dati, content_type='application/json').status_code, 403)  # chiave non impostata
        with self.settings(TRASPORTI_GPS_TOKEN='segreto'):
            self.assertEqual(self.client.post(url, dati, content_type='application/json', HTTP_X_TRASPORTI_TOKEN='no').status_code, 403)
            r = self.client.post(url, dati, content_type='application/json', HTTP_X_TRASPORTI_TOKEN='segreto')
        self.assertEqual(r.json()['salvate'], 1)
        self.assertEqual(len(r.json()['scartate']), 2)
        p = PosizioneMezzo.objects.get()
        self.assertEqual((p.mezzo, p.velocita_kmh, p.fonte), (self.mezzo, 54, 'GPS'))

    def test_dettaglio_riga_gps(self):
        from . import gps
        s = self._servizio(stato='IN_ORARIO')
        self.client.force_login(self.ufficio)
        r = self.client.get(reverse('turni:tr_dashboard') + f'?s={s.pk}')
        self.assertContains(r, 'Nessuna posizione ricevuta oggi')
        gps.registra_posizione(self.mezzo, 38.0, 13.0, velocita=60)
        r = self.client.get(reverse('turni:tr_dashboard') + f'?s={s.pk}')
        self.assertContains(r, 'km allo scarico, arrivo stimato')


class ServiziPrefatture(TestCase):
    """Step 8 (richiesta #65): scheda Servizi con filtro mese/cliente, riepilogo pre-fatture ed Excel."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from .models import DocumentoServizio, Servizio
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.ton = ClienteTrasporti.objects.create(nome='Cliente Tonnellate', fatturazione='TONNELLATA', tariffa=Decimal('9.50'))
        cls.via = ClienteTrasporti.objects.create(nome='Cliente Viaggi', fatturazione='VIAGGIO', tariffa=Decimal('400'))
        cls.sarco = ClienteTrasporti.objects.create(nome='Sarco', tipo='SARCO')
        g = date(2026, 11, 10)
        cls.a = Servizio.objects.create(data=g, cliente=cls.ton, quantita_t=Decimal('30'), stato='CONCLUSO')
        cls.b = Servizio.objects.create(data=g, cliente=cls.ton, quantita_t=Decimal('28.4'), stato='CONCLUSO')
        Servizio.objects.create(data=g, cliente=cls.ton, quantita_t=Decimal('25'), stato='ANNULLATO')
        Servizio.objects.create(data=g, cliente=cls.via, stato='PROGRAMMATO')
        Servizio.objects.create(data=g, cliente=cls.sarco, quantita_t=Decimal('30'), stato='CONCLUSO')
        Servizio.objects.create(data=date(2026, 12, 1), cliente=cls.ton, quantita_t=Decimal('30'), stato='CONCLUSO')
        DocumentoServizio.objects.create(servizio=cls.a, tipo='FIR', file=SimpleUploadedFile('fir.pdf', b'%PDF'))

    def setUp(self):
        self.client.force_login(self.ufficio)

    def test_riepilogo(self):
        righe = tr.prefatture(tr.servizi_del_mese(date(2026, 11, 1)))
        self.assertEqual([r['cliente'].nome for r in righe], ['Cliente Tonnellate', 'Cliente Viaggi'])  # Sarco no
        ton, via = righe
        self.assertEqual(ton['viaggi'], 2)  # l'annullato e quello di dicembre non contano
        self.assertEqual(str(ton['importo']), '554.80')  # 58,4 t × 9,50
        self.assertEqual(ton['mancano'], ['1 senza FIR', '2 con il peso di partenza'])  # step 4: conta il peso a destino
        self.b.numero_fir = 'RENTRI-123'  # basta il numero del FIR digitale
        self.b.save()
        self.assertEqual(tr.prefatture(tr.servizi_del_mese(date(2026, 11, 1)))[0]['mancano'], ['2 con il peso di partenza'])
        self.assertEqual(str(via['importo']), '400.00')
        self.assertIn('1 non concluso', via['mancano'])

    def test_pagina_e_filtro(self):
        r = self.client.get(reverse('turni:tr_servizi') + '?mese=2026-11')
        self.assertContains(r, 'Pre-fatture')
        self.assertContains(r, 'Cliente Viaggi')
        self.assertContains(r, '4 servizi')
        r = self.client.get(reverse('turni:tr_servizi') + f'?mese=2026-11&cliente={self.ton.pk}')
        self.assertContains(r, '2 servizi')
        self.assertNotContains(r, 'Cliente Viaggi</b>')

    def test_excel(self):
        r = self.client.get(reverse('turni:tr_servizi_excel') + '?mese=2026-11')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Trasporti 2026-11.xlsx', r['Content-Disposition'])
        wb = openpyxl.load_workbook(BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ['Pre-fatture', 'Servizi'])
        self.assertEqual(wb['Pre-fatture']['A3'].value, 'Cliente Tonnellate')
        self.assertEqual(wb['Pre-fatture']['F3'].value, 554.8)
        self.assertEqual(wb['Servizi'].max_row, 6)  # 2 righe di testa + 4 servizi

    def test_numero_fir_dal_dettaglio(self):
        r = self.client.post(reverse('turni:tr_intervieni', args=[self.b.pk]), {'azione': 'fir', 'numero_fir': ' ABC 123 '})
        self.assertEqual(r.status_code, 302)
        self.b.refresh_from_db()
        self.assertEqual(self.b.numero_fir, 'ABC 123')
        self.assertTrue(self.b.eventi.filter(testo='Numero FIR ABC 123').exists())

    def test_solo_ufficio(self):
        self.client.logout()
        r = self.client.get(reverse('turni:tr_servizi'))
        self.assertNotEqual(r.status_code, 200)


class LogisticaBasi(TestCase):
    """Logistica step 1 (richiesta #73): settimana dei luoghi, note e avvisi, mezzi per prodotto e sito, omologhe, vettori."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from .models import EccezioneProdotto, Omologa, Prodotto, Servizio, Vettore
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.piatt = LuogoTrasporti.objects.create(nome='Piattaforma Prova', tipo='PIATTAF', mezzi_ammessi='VASCA', mezzo_preferito='VASCA')
        cls.vetreria = LuogoTrasporti.objects.create(nome='Vetreria Prova', tipo='VETRERIA')
        cls.disc = LuogoTrasporti.objects.create(nome='Discarica Prova', tipo='DISCARICA')
        cls.sabbia = Prodotto.objects.create(nome='Sabbia silicea', natura='TERZI', rifiuto=False, mezzi_ammessi='VASCA,CISTERNA', mezzo_preferito='CISTERNA')
        EccezioneProdotto.objects.create(prodotto=cls.sabbia, luogo=cls.vetreria, mezzo='VASCA', nota='caricano con la pala')
        cls.omologa = Omologa.objects.create(luogo=cls.disc, numero='12/26', scadenza=date(2026, 12, 20), rilasciata_il=date(2026, 1, 1), quantita_t=Decimal('100'))
        Servizio.objects.create(data=date(2026, 11, 5), scarico=cls.disc, quantita_t=Decimal('60'), stato='CONCLUSO')
        Servizio.objects.create(data=date(2026, 11, 6), scarico=cls.disc, quantita_t=Decimal('30'), stato='PROGRAMMATO')  # non conta
        cls.vettore = Vettore.objects.create(nome='Trasporti Prova', accordo='CONTRATTO', scarico='DOPO', puo_trattenere=True)

    def setUp(self):
        self.client.force_login(self.ufficio)

    def test_settimana_con_avviso_e_chiusura(self):
        from . import logistica as lg
        from .models import NotaLuogo
        lunedi = date(2026, 12, 7)
        NotaLuogo.objects.create(luogo=self.piatt, testo='Macchine in manutenzione', dal=date(2026, 12, 9), al=date(2026, 12, 11), effetto='FERMO')
        NotaLuogo.objects.create(luogo=self.piatt, testo='Solo mattina', dal=date(2026, 12, 8), effetto='LIMITATO')
        stati = [g['stato'] for g in lg.settimana(self.piatt, lunedi)]
        self.assertEqual(stati, ['aperto', 'limitato', 'fermo', 'fermo', 'fermo', 'chiuso', 'chiuso'])
        self.assertEqual(lg.luoghi_con_avvisi(lunedi), {self.piatt.pk})
        self.assertEqual(lg.luoghi_con_avvisi(date(2026, 12, 14)), set())

    def test_mezzo_per_prodotto_e_sito(self):
        from . import logistica as lg
        self.assertEqual(lg.mezzo_per(self.sabbia, self.vetreria)[0], 'VASCA')  # l'eccezione del sito vince
        self.assertEqual(lg.mezzo_per(self.sabbia)[0], 'CISTERNA')  # il preferito del prodotto
        self.assertEqual(lg.mezzo_per(self.sabbia, self.piatt)[0], 'VASCA')  # il luogo ammette solo la vasca

    def test_omologa(self):
        from . import logistica as lg
        st = lg.stato_omologa(self.omologa, oggi=date(2026, 12, 4))
        self.assertEqual(st['conferite'], 60)
        self.assertEqual(st['restano'], 40)
        self.assertEqual(st['barra'], 60)
        self.assertIn('in scadenza tra 16 giorni', st['avviso'][0])

    def test_pagina_luoghi_e_note(self):
        url = reverse('turni:tr_luoghi')
        r = self.client.post(reverse('turni:tr_luogo_note', args=[self.piatt.pk]),
                             {'azione': 'avviso', 'testo': 'Lavori interni', 'dal': '2026-12-09', 'al': '2026-12-10', 'effetto': 'FERMO', 'torna': f'?id={self.piatt.pk}&sett=2026-12-07'})
        self.assertRedirects(r, url + f'?id={self.piatt.pk}&sett=2026-12-07', fetch_redirect_response=False)
        self.client.post(reverse('turni:tr_luogo_note', args=[self.piatt.pk]), {'azione': 'nota', 'testo': 'Il venerdì chiudono alle 12'})
        r = self.client.get(url + f'?id={self.piatt.pk}&sett=2026-12-07')
        self.assertContains(r, 'Lavori interni')
        self.assertContains(r, 'Il venerdì chiudono alle 12')
        self.assertContains(r, 'lg-giorno fermo', count=2)
        self.assertContains(r, '✓ Vasca ★ preferito')
        r = self.client.get(url + '?f=avvisi&sett=2026-12-07')
        self.assertContains(r, 'Piattaforma Prova')
        self.assertNotContains(r, 'Vetreria Prova</b>')
        r = self.client.get(url + f'?id={self.disc.pk}')
        self.assertContains(r, 'n. 12/26')

    def test_prodotti_vettori_e_moduli(self):
        r = self.client.get(reverse('turni:tr_prodotti') + f'?id={self.sabbia.pk}')
        self.assertContains(r, 'Eccezione · Vetreria Prova')
        self.assertContains(r, 'Silos / cisterna ★ preferito')
        r = self.client.get(reverse('turni:tr_vettori') + f'?id={self.vettore.pk}')
        self.assertContains(r, 'carica oggi, scarica il giorno dopo')
        r = self.client.post(reverse('turni:tr_nuovo', args=['luogo']), {'nome': 'Porto Prova', 'tipo': 'PORTO', 'raggio_m': 500, 'giorni_apertura': ['0', '1', '2', '3', '4', '5', '6'],
                                                                       'mezzi_ammessi': ['CISTERNA', 'VASCA'], 'sosta_gratuita_ore': 48, 'attivo': 'on'})
        self.assertEqual(r.status_code, 302)
        porto = LuogoTrasporti.objects.get(nome='Porto Prova')
        self.assertEqual((porto.mezzi_ammessi, porto.giorni_apertura, porto.sosta_gratuita_ore), ('VASCA,CISTERNA', '0123456', 48))
        r = self.client.get(reverse('turni:tr_modifica', args=['luogo', porto.pk]))
        self.assertContains(r, 'value="CISTERNA" id="id_mezzi_ammessi_1" checked')
        r = self.client.post(reverse('turni:tr_nuovo', args=['omologa']), {'luogo': self.disc.pk, 'numero': '13/26', 'scadenza': '2027-06-30'})
        self.assertRedirects(r, reverse('turni:tr_luoghi') + f'?id={self.disc.pk}', fetch_redirect_response=False)


class LogisticaCarichi(TestCase):
    """Logistica step 2 (richiesta #74): carichi della settimana, Richiesto → Affidato → Ricevuto, con la cronologia."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from .models import NotaLuogo, Prodotto, Vettore
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.autista = Dipendente.objects.create(nome='RALLO GASPARE', mansione='AUTISTA')
        cls.piatt = LuogoTrasporti.objects.create(nome='Piattaforma Prova', tipo='PIATTAF')
        cls.vetreria = LuogoTrasporti.objects.create(nome='Vetreria Prova', tipo='VETRERIA')
        cls.rottame = Prodotto.objects.create(nome='Rottame', natura='IN', cer='15 01 07', peso_medio_t=Decimal('30'))
        cls.mps = Prodotto.objects.create(nome='Vetro MPS', natura='MPS', rifiuto=False, peso_medio_t=Decimal('28'))
        cls.vettore = Vettore.objects.create(nome='Trasporti Prova', accordo='CONTRATTO')
        cls.lunedi = date(2026, 12, 7)
        NotaLuogo.objects.create(luogo=cls.piatt, testo='Manutenzione', dal=date(2026, 12, 9), al=date(2026, 12, 9), effetto='FERMO')

    def setUp(self):
        self.client.force_login(self.ufficio)

    def test_griglia_e_numeri(self):
        from decimal import Decimal

        from . import logistica as lg
        lg.richiedi('IN', self.piatt, self.lunedi, 2, self.rottame)
        c = lg.richiedi('IN', self.piatt, date(2026, 12, 9), 1, self.rottame, Decimal('25'))[0]  # giorno fermo
        lg.richiedi('OUT', self.vetreria, self.lunedi, 1, self.mps)  # in uscita: non conta in entrata
        g = lg.griglia('IN', self.lunedi)
        self.assertEqual(len(g['giorni']), 5)
        self.assertEqual([r['luogo'] for r in g['righe']], [self.piatt])
        celle = g['righe'][0]['celle']
        self.assertEqual(len(celle[0]['carichi']), 2)
        self.assertTrue(celle[2]['attenzione'])  # c'è un carico nel giorno di fermo
        self.assertEqual(g['tonnellate'][0], Decimal('60'))  # peso medio del prodotto
        self.assertEqual(g['tonnellate'][2], Decimal('25'))
        self.assertEqual({k: g['numeri'][k] for k in ('richiesti', 'affidati', 'da_affidare', 'arrivati')}, {'richiesti': 3, 'affidati': 0, 'da_affidare': 3, 'arrivati': 0})
        lg.affida(c, self.vettore)
        lg.arrivato(c, 'DDT-1', Decimal('24.5'))
        g = lg.griglia('IN', self.lunedi)
        self.assertEqual({k: g['numeri'][k] for k in ('richiesti', 'affidati', 'da_affidare', 'arrivati')}, {'richiesti': 3, 'affidati': 1, 'da_affidare': 2, 'arrivati': 1})
        self.assertEqual(g['tonnellate'][2], Decimal('24.5'))  # conta il peso arrivato
        lg.annulla(c)
        self.assertEqual(lg.griglia('IN', self.lunedi)['numeri']['richiesti'], 2)
        # un carico di sabato aggiunge sabato e domenica
        lg.richiedi('IN', self.piatt, date(2026, 12, 12))
        self.assertEqual(len(lg.griglia('IN', self.lunedi)['giorni']), 7)

    def test_pagina_e_azioni(self):
        from .models import Carico
        url = reverse('turni:tr_carichi')
        r = self.client.post(reverse('turni:tr_carichi_nuovo'), {'verso': 'IN', 'luogo': self.piatt.pk, 'prodotto': self.rottame.pk,
                                                                   'giorno': '2026-12-09', 'quanti': '2', 'torna': '?v=IN'}, follow=True)
        self.assertContains(r, '2 carichi richiesti per Mer 9')
        self.assertContains(r, 'Attenzione: Mer 9 Piattaforma Prova è fermo (Manutenzione)')
        c = Carico.objects.filter(luogo=self.piatt).first()
        self.assertEqual(Carico.objects.filter(luogo=self.piatt).count(), 2)
        r = self.client.get(url, {'v': 'IN', 'sett': '2026-12-07', 'sel': c.pk})
        self.assertContains(r, 'Piattaforma Prova')
        self.assertContains(r, 'class="lc-cella fermo attenzione"')
        self.assertContains(r, 'Trasporti Prova')
        self.assertContains(r, 'Rallo Gaspare')  # tra i nostri autisti
        azione = reverse('turni:tr_carico', args=[c.pk])
        self.client.post(azione, {'azione': 'affida', 'chi': f'v{self.vettore.pk}'})
        self.client.post(azione, {'azione': 'sposta', 'giorno': '2026-12-10'})
        self.client.post(azione, {'azione': 'affida', 'chi': f'a{self.autista.pk}'})
        self.client.post(azione, {'azione': 'arrivato', 'numero_ddt': ' 0458 ', 'peso': '28,4'})
        c.refresh_from_db()
        self.assertEqual((c.stato, c.giorno, c.vettore, c.autista, c.numero_ddt, str(c.peso_arrivato_t)),
                         ('ARRIVATO', date(2026, 12, 10), None, self.autista, '0458', '28.4'))
        testi = list(c.eventi.order_by('pk').values_list('testo', flat=True))
        self.assertEqual(testi, ['Richiesto per Mer 9 · Rottame', 'Affidato a Trasporti Prova', 'Spostato da Mer 9 a Gio 10',
                                 'Affidato a Sarco · ' + self.autista.nome_breve, 'Ricevuto · DDT 0458 · 28.4 t'])
        self.client.post(azione, {'azione': 'annulla', 'motivo': 'disdetto'})
        c.refresh_from_db()
        self.assertEqual(c.stato, 'ANNULLATO')
        # in uscita: «Consegnato» al posto di «Ricevuto», e le righe sono i luoghi di consegna
        self.client.post(reverse('turni:tr_carichi_nuovo'), {'verso': 'OUT', 'luogo': self.vetreria.pk, 'prodotto': self.mps.pk, 'giorno': '2026-12-08'})
        u = Carico.objects.get(verso='OUT')
        self.client.post(reverse('turni:tr_carico', args=[u.pk]), {'azione': 'arrivato'})
        r = self.client.get(url, {'v': 'OUT', 'sett': '2026-12-07', 'sel': u.pk})
        self.assertContains(r, 'Consegnato')
        self.assertContains(r, 'Vetreria Prova')
        self.assertNotContains(r, 'Piattaforma Prova</b>')

    def test_richiesta_senza_luogo_e_solo_ufficio(self):
        r = self.client.post(reverse('turni:tr_carichi_nuovo'), {'verso': 'IN', 'giorno': '2026-12-09'}, follow=True)
        self.assertContains(r, 'Scegli il luogo e il giorno del carico.')
        operaio = User.objects.create_user('operaio', password='x')
        Dipendente.objects.create(nome='ROSSI MARIO', utente=operaio)
        self.client.force_login(operaio)
        self.assertNotEqual(self.client.get(reverse('turni:tr_carichi')).status_code, 200)


class LogisticaPrevisione(TestCase):
    """Logistica step 3 (richiesta #75): quanto arriva in piazzale ogni giorno, soglia e chi può aspettare."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from .models import ImpostazioniLogistica, Prodotto, Vettore
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.piatt = LuogoTrasporti.objects.create(nome='Piattaforma Prova · Enna', tipo='PIATTAF')
        cls.rottame = Prodotto.objects.create(nome='Rottame', natura='IN', peso_medio_t=Decimal('30'))
        cls.dopo = Vettore.objects.create(nome='Rossi', scarico='DOPO', puo_trattenere=True, telefono='333 1234567')
        cls.giornata = Vettore.objects.create(nome='Blu', scarico='GIORNATA')
        ImpostazioniLogistica.objects.create(soglia_t=100, dirette_t=10)
        cls.lunedi = date(2026, 12, 7)

    def setUp(self):
        self.client.force_login(self.ufficio)

    def _carichi(self, giorno, n, vettore):
        from . import logistica as lg
        for c in lg.richiedi('IN', self.piatt, giorno, n, self.rottame):
            lg.affida(c, vettore)

    def test_arrivi_per_giorno_e_soglia(self):
        from decimal import Decimal

        from . import logistica as lg
        self._carichi(self.lunedi, 2, self.dopo)  # caricano lunedì, scaricano martedì
        self._carichi(self.lunedi + timedelta(days=1), 2, self.giornata)  # martedì in giornata
        self._carichi(self.lunedi - timedelta(days=3), 1, self.dopo)  # venerdì prima: arriva sabato, fuori settimana lavorativa
        p = lg.previsione(self.lunedi)
        self.assertEqual(p['per_giorno'][:3], [Decimal('10'), Decimal('130'), Decimal('10')])  # 10 t di consegne dirette ogni giorno
        self.assertEqual([c['giorno'] for c in p['pieni']], [self.lunedi + timedelta(days=1)])
        self.assertEqual(p['pieni'][0]['oltre'], Decimal('30'))
        self.assertEqual(p['celle'][0]['tono'], 'verde')
        g = lg.griglia('IN', self.lunedi)
        self.assertEqual(g['tonnellate'][:2], [Decimal('60'), Decimal('60')])  # «partono»: per giorno di carico
        # chi può aspettare: solo Rossi (Blu scarica in giornata), con il messaggio pronto
        a = lg.chi_puo_aspettare(self.lunedi + timedelta(days=1))
        self.assertEqual([v['vettore'] for v in a['voci']], [self.dopo])
        self.assertEqual(a['voci'][0]['quanti'], 2)
        self.assertIn('martedì 8 il nostro piazzale è pieno: potete scaricare mercoledì 9 i 2 carichi di Enna', a['voci'][0]['messaggio'])
        spostati, dopo = lg.rinvia(self.dopo, self.lunedi + timedelta(days=1))
        self.assertEqual((len(spostati), dopo), (2, self.lunedi + timedelta(days=2)))
        p = lg.previsione(self.lunedi)
        self.assertEqual(p['per_giorno'][1:3], [Decimal('70'), Decimal('70')])
        self.assertEqual(p['pieni'], [])
        self.assertEqual(spostati[0].eventi.first().testo, 'Scarica Mer 9 invece di Mar 8: piazzale pieno')
        self.assertEqual(lg.chi_puo_aspettare(self.lunedi + timedelta(days=2))['voci'], [])  # hanno già aspettato una volta
        # di venerdì si rinvia a lunedì
        self.assertEqual(lg.giorno_lavorativo_dopo(date(2026, 12, 11)), date(2026, 12, 14))

    def test_pagina_avviso_rinvio_e_soglia(self):
        from .models import ImpostazioniLogistica
        self._carichi(self.lunedi, 2, self.dopo)
        self._carichi(self.lunedi + timedelta(days=1), 2, self.giornata)
        url = reverse('turni:tr_carichi')
        r = self.client.get(url, {'v': 'IN', 'sett': '2026-12-07'})
        self.assertContains(r, 'Martedì 8 arrivano ~130 t')
        self.assertContains(r, 'Martedì 8: 30 t oltre la soglia')
        self.assertContains(r, 'Rossi · 2 carichi · ~60 t')
        self.assertContains(r, 'https://wa.me/393331234567?text=')
        self.assertContains(r, 'Ha detto sì: scarica mercoledì 9')
        self.assertNotContains(r, 'Blu · ')
        self.assertContains(r, 'class="rosso">~130 t ⚠')
        r = self.client.post(reverse('turni:tr_carichi_rinvia'), {'vettore': self.dopo.pk, 'giorno': '2026-12-08', 'torna': '?v=IN&sett=2026-12-07'}, follow=True)
        self.assertContains(r, 'Rossi: 2 carichi scaricano Mer 9 invece di Mar 8.')
        self.assertNotContains(r, 'Martedì 8 arrivano')
        # in uscita niente righe degli arrivi
        self.assertNotContains(self.client.get(url, {'v': 'OUT', 'sett': '2026-12-07'}), 'Arrivano in piazzale')
        # la soglia si cambia dalla pagina
        r = self.client.post(reverse('turni:tr_carichi_soglia'), {'soglia_t': '50', 'dirette_t': '0', 'torna': '?v=IN&sett=2026-12-07'}, follow=True)
        self.assertContains(r, 'Soglia 50 t al giorno')
        self.assertEqual(ImpostazioniLogistica.attuali().soglia_t, 50)
        r = self.client.post(reverse('turni:tr_carichi_soglia'), {'soglia_t': 'mille'}, follow=True)
        self.assertContains(r, 'Scrivi le tonnellate come numero intero.')


class LogisticaDdt(TestCase):
    """Logistica step 4 (richiesta #76): partenza con il DDT, DDT scaricati del vettore, andamento per cliente, pre-fatture a destino."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from .models import Prodotto, Vettore
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.ottaviano = LuogoTrasporti.objects.create(nome='Vetreria Campana · Ottaviano', tipo='VETRERIA')
        cls.marsala = LuogoTrasporti.objects.create(nome='Vetreria del Sud · Marsala', tipo='VETRERIA')
        cls.mps = Prodotto.objects.create(nome='Vetro MPS', natura='MPS', rifiuto=False, peso_medio_t=Decimal('28'))
        cls.rossi = Vettore.objects.create(nome='Rossi', telefono='3331234567')
        cls.lunedi = date(2026, 12, 7)

    def setUp(self):
        self.client.force_login(self.ufficio)

    def _carico(self, luogo, giorno, ddt=''):
        from . import logistica as lg
        c = lg.richiedi('OUT', luogo, giorno, 1, self.mps)[0]
        lg.affida(c, self.rossi)
        if ddt:
            lg.partito(c, ddt, giorno)
        return c

    def test_leggi_e_controlla(self):
        from decimal import Decimal

        from . import logistica as lg
        a = self._carico(self.ottaviano, self.lunedi, '0458')
        b = self._carico(self.marsala, self.lunedi, '0470')
        righe = lg.leggi_ddt('0458 Ottaviano 09/12 29,1\n458bis\n\n0470 Napoli 10/12 30.2 t\n0999 Marsala\nciao', oggi=date(2026, 12, 10))
        self.assertEqual([(r['numero'], r['luogo'], r['il'], r['peso']) for r in righe],
                         [('0458', 'Ottaviano', date(2026, 12, 9), Decimal('29.1')), ('458bis', '', None, None),
                          ('0470', 'Napoli', date(2026, 12, 10), Decimal('30.2')), ('0999', 'Marsala', None, None)])
        lg.controlla_ddt(righe)
        self.assertEqual([r['esito'] for r in righe], ['ok', 'non_trovato', 'sito', 'non_trovato'])
        self.assertEqual(righe[0]['carico'], a)
        self.assertEqual(righe[2]['carico'], b)
        self.assertEqual(lg.leggi_ddt('458 Ottaviano 31/12', oggi=date(2027, 1, 2))[0]['il'], date(2026, 12, 31))  # a cavallo d'anno
        self.assertEqual(lg.controlla_ddt(lg.leggi_ddt('458'))[0]['carico'], a)  # gli zeri davanti non contano
        fatti = lg.registra_ddt(righe)
        self.assertEqual(fatti, [a])
        a.refresh_from_db()
        self.assertEqual((a.stato, a.arrivato_il, a.peso_arrivato_t, a.numero_ddt), ('ARRIVATO', date(2026, 12, 9), Decimal('29.1'), '0458'))
        self.assertEqual(lg.controlla_ddt(lg.leggi_ddt('0458 Ottaviano'))[0]['esito'], 'gia')

    def test_andamento(self):
        from . import logistica as lg
        for g in range(3):
            self._carico(self.ottaviano, self.lunedi + timedelta(days=g), f'10{g}')
        c = self._carico(self.marsala, self.lunedi + timedelta(days=3))
        lg.arrivato(c)  # consegnato prima del previsto
        oggi = self.lunedi + timedelta(days=1)
        g = lg.griglia('OUT', self.lunedi, oggi=oggi)
        per = {r['luogo'].nome: r['andamento']['testo'] for r in g['righe']}
        self.assertEqual(per, {'Vetreria Campana · Ottaviano': 'indietro di 2', 'Vetreria del Sud · Marsala': 'avanti di 1'})
        self.assertEqual(g['numeri']['indietro'], 1)
        self.assertEqual(g['numeri']['senza_conferma'], 1)  # partito lunedì, oggi è martedì
        self.assertEqual(g['consegne'][3], (1, 1))

    def test_pagina_partito_sollecito_e_registra(self):
        from .models import Carico
        lunedi = date(2026, 11, 30)  # settimana passata: il sollecito compare dal giorno dopo la partenza
        c = self._carico(self.ottaviano, lunedi)
        azione = reverse('turni:tr_carico', args=[c.pk])
        self.client.post(azione, {'azione': 'partito', 'numero_ddt': '0464', 'peso': '28', 'il': '2026-11-30'})
        c.refresh_from_db()
        self.assertEqual((c.stato, c.numero_ddt, c.partito_il), ('PARTITO', '0464', lunedi))
        r = self.client.get(reverse('turni:tr_carichi'), {'v': 'OUT', 'sett': '2026-11-30', 'sel': c.pk})
        self.assertContains(r, 'ci manca la conferma di scarico del DDT 0464 (partito lunedì 30)')
        self.assertContains(r, 'https://wa.me/393331234567?text=')
        self.assertContains(r, 'Consegnato / previsto')
        dati = {'verso': 'OUT', 'testo': '0464 Ottaviano 01/12 27,9\n0999 Marsala', 'torna': '?v=OUT&sett=2026-11-30'}
        r = self.client.post(reverse('turni:tr_carichi_ddt'), dati)
        self.assertContains(r, '1 su 2 tornano')
        self.assertContains(r, 'Registra quello che torna')
        self.assertEqual(Carico.objects.get(pk=c.pk).stato, 'PARTITO')  # controllare non registra
        r = self.client.post(reverse('turni:tr_carichi_ddt'), dict(dati, azione='registra'), follow=True)
        self.assertContains(r, '1 DDT registrato: 0464.')
        self.assertContains(r, 'Da controllare: 0999.')
        c.refresh_from_db()
        self.assertEqual((c.stato, c.arrivato_il, str(c.peso_arrivato_t)), ('ARRIVATO', date(2026, 12, 1), '27.9'))
        r = self.client.post(reverse('turni:tr_carichi_ddt'), {'verso': 'OUT', 'testo': 'niente qui'}, follow=True)
        self.assertContains(r, 'Nessuna riga da leggere')

    def test_prefatture_con_arrivo_a_destino(self):
        from decimal import Decimal

        from .models import Servizio
        cliente = ClienteTrasporti.objects.create(nome='Terzi Prova', fatturazione='TONNELLATA', tariffa=Decimal('10'))
        Servizio.objects.create(data=date(2026, 11, 30), arrivato_il=date(2026, 12, 1), cliente=cliente, quantita_t=Decimal('29'),
                                peso_destino_t=Decimal('28.6'), stato='CONCLUSO', numero_fir='F1')
        self.assertEqual(tr.prefatture(tr.servizi_del_mese(date(2026, 11, 1))), [])  # spedito il 30/11, arrivato l'1/12: dicembre
        riga = tr.prefatture(tr.servizi_del_mese(date(2026, 12, 1)))[0]
        self.assertEqual((riga['tonnellate'], str(riga['importo']), riga['mancano']), (Decimal('28.6'), '286.00', []))


class LogisticaSemirimorchi(TestCase):
    """Logistica step 5 (richiesta #77): dove sono i semirimorchi Sarco, cosa portano, sosta gratuita nei porti, fermi carichi."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from .models import Prodotto
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.salvo = Dipendente.objects.create(nome='RIZZO SALVO', mansione='AUTISTA')
        cls.sede = LuogoTrasporti.objects.create(nome='Piazzale Sarco', tipo='SEDE')
        cls.porto = LuogoTrasporti.objects.create(nome='Porto di Catania', tipo='PORTO', sosta_gratuita_ore=72)
        cls.marsala = LuogoTrasporti.objects.create(nome='Vetreria del Sud · Marsala', tipo='VETRERIA')
        cls.ottaviano = LuogoTrasporti.objects.create(nome='Vetreria Campana · Ottaviano', tipo='VETRERIA')
        cls.mps = Prodotto.objects.create(nome='Vetro misto MPS', natura='MPS', rifiuto=False, peso_medio_t=Decimal('28'))
        cls.sr1 = MezzoTrasporto.objects.create(targa='XA101SR', tipo='SEMIRIM')
        cls.sr2 = MezzoTrasporto.objects.create(targa='XA102SR', tipo='SEMIRIM')
        MezzoTrasporto.objects.create(targa='TR001', tipo='TRATTORE')

    def setUp(self):
        self.client.force_login(self.ufficio)

    def _t(self, g, h, mi=0):
        from datetime import datetime
        return timezone.make_aware(datetime(2026, 11 if g > 20 else 12, g, h, mi))

    def _storia(self):
        from decimal import Decimal

        from . import logistica as lg
        lg.registra_movimento(self.sr1, 'SCARICATO', self._t(28, 10), self.marsala, autista=self.salvo)
        lg.registra_movimento(self.sr1, 'LASCIATO', self._t(28, 18), self.sede, autista=self.salvo)
        lg.registra_movimento(self.sr1, 'CARICATO', self._t(2, 9, 15), self.sede, prodotto=self.mps, quantita_t=Decimal('28.6'),
                              destinazione=self.ottaviano, numero_ddt='0464', autista=self.salvo, dall_app=True)
        lg.registra_movimento(self.sr1, 'LASCIATO', self._t(2, 14, 30), self.porto, autista=self.salvo, dall_app=True)
        lg.registra_movimento(self.sr2, 'CARICATO', self._t(30, 10), self.sede, prodotto=self.mps, destinazione=self.marsala)
        lg.registra_movimento(self.sr2, 'LASCIATO', self._t(30, 11), self.sede)

    def test_stato_e_avvisi(self):
        from . import logistica as lg
        self._storia()
        ora = self._t(4, 10)
        st = lg.stato_semirimorchio(self.sr1, ora=ora)
        self.assertEqual((st['stato'], st['dove'], st['cosa'], st['per_chi']),
                         ('CARICO', 'Porto di Catania', 'Vetro misto MPS · 28,6 t · DDT 0464', 'Vetreria Campana · Ottaviano'))
        self.assertEqual(st['sosta'], 'gratuita fino a domani alle 14:30')
        self.assertEqual(st['avvisi'], [('Porto di Catania: la sosta gratuita di XA101SR scade domani alle 14:30. Va ritirato o si paga la sosta.', 'arancio')])
        self.assertIn('ora si paga', lg.stato_semirimorchio(self.sr1, ora=self._t(6, 10))['avvisi'][0][0])
        st2 = lg.stato_semirimorchio(self.sr2, ora=ora)
        self.assertEqual(st2['avvisi'], [('XA102SR è carico e fermo a Piazzale Sarco da 3 giorni (vetro misto mps per Vetreria del Sud · Marsala).', 'rosso')])
        self.assertEqual(lg.stato_semirimorchio(self.sr2, ora=self._t(1, 10))['avvisi'], [])  # dopo 1 giorno ancora niente
        lg.registra_movimento(self.sr1, 'PRESO', self._t(4, 9), autista=self.salvo)
        st = lg.stato_semirimorchio(self.sr1, ora=ora)
        self.assertEqual((st['stato'], st['dove'], st['avvisi'], st['per_chi']), ('VIAGGIO', 'Agganciato da Salvo', [], 'Vetreria Campana · Ottaviano'))
        nuovo = MezzoTrasporto.objects.create(targa='XA103SR', tipo='SEMIRIM')
        self.assertEqual(lg.stato_semirimorchio(nuovo, ora=ora)['stato'], 'NUOVO')

    def test_nel_tempo(self):
        from . import logistica as lg
        self._storia()
        g = lg.nel_tempo(date(2026, 11, 30), ora=self._t(4, 10))
        self.assertEqual([r['mezzo'].targa for r in g['righe']], ['XA101SR', 'XA102SR'])  # solo i semirimorchi
        celle = g['righe'][0]['celle']
        self.assertEqual([(c['tipo'], c['col'], c['span'], c['futuro']) for c in celle],
                         [('vuoto', 1, 5, False), ('viaggio', 6, 1, False), ('gratis', 7, 3, False), ('gratis', 10, 3, True), ('paga', 13, 6, True)])
        self.assertEqual((celle[2]['testo'], celle[3]['testo'], celle[4]['testo']), ('Porto Catania · carico · gratis', '', 'a pagamento'))
        self.assertEqual([c['tipo'] for c in g['righe'][1]['celle']], ['viaggio', 'carico', 'paga', 'paga'])  # carica lunedì alle 10, dopo 3 giorni fermo diventa rosso
        self.assertEqual(g['adesso'], {'col': 9, 'dopo': True})
        self.assertEqual(len(g['avvisi']), 2)

    def test_pagine(self):
        from .models import MovimentoSemirimorchio
        from . import logistica as lg
        lg.registra_movimento(self.sr1, 'LASCIATO', timezone.now() - timedelta(days=2), self.porto)
        r = self.client.get(reverse('turni:tr_semirimorchi'))
        self.assertContains(r, 'XA101SR')
        self.assertContains(r, 'la sosta gratuita di XA101SR scade domani')
        self.assertContains(r, 'Mezzi nel tempo')
        self.assertNotContains(r, 'TR001')
        r = self.client.get(reverse('turni:tr_mezzi'), {'id': self.sr1.pk})
        self.assertContains(r, 'Mezzi nel tempo')
        self.assertContains(r, 'Vuoto · Porto di Catania')
        url = reverse('turni:tr_semirimorchio', args=[self.sr1.pk])
        r = self.client.post(url, {'azione': 'PRESO', 'torna': f'?sel={self.sr1.pk}'}, follow=True)
        self.assertContains(r, 'XA101SR: «Prendo il semirimorchio» segnato.')
        self.assertEqual(lg.stato_semirimorchio(self.sr1)['stato'], 'VIAGGIO')
        r = self.client.post(url, {'azione': 'BOH'}, follow=True)
        self.assertContains(r, 'Scegli cosa è successo.')
        domani = timezone.localtime() + timedelta(days=1)
        r = self.client.post(url, {'azione': 'SCARICATO', 'quando': f'{domani:%Y-%m-%dT%H:%M}'}, follow=True)
        self.assertContains(r, 'non può essere nel futuro')
        r = self.client.post(url, {'azione': 'SCARICATO', 'foto_ddt': SimpleUploadedFile('ddt.exe', b'x')}, follow=True)
        self.assertContains(r, 'La foto del DDT deve essere')
        r = self.client.post(url, {'azione': 'SCARICATO', 'luogo': self.marsala.pk, 'foto_ddt': SimpleUploadedFile('ddt.jpg', b'x')}, follow=True)
        self.assertEqual(MovimentoSemirimorchio.objects.filter(semirimorchio=self.sr1).count(), 3)
        self.assertEqual(self.client.post(reverse('turni:tr_semirimorchio', args=[MezzoTrasporto.objects.get(targa='TR001').pk]), {'azione': 'PRESO'}).status_code, 404)


class LogisticaDanni(LogisticaSemirimorchi):
    """Logistica step 6 (richiesta #78): presa in consegna «in ordine», danni con foto, fermo del mezzo, bollini nella settimana."""

    test_stato_e_avvisi = test_nel_tempo = test_pagine = None

    def test_danno_fermo_e_riparato(self):
        from .models import EventoMezzo, Intervento, Macchina
        from . import logistica as lg
        self._storia()
        lg.registra_evento_mezzo(self.sr1, 'IN_ORDINE', self._t(2, 9), autista=self.salvo, dall_app=True)
        d = lg.registra_evento_mezzo(self.sr1, 'DANNO', self._t(3, 8), descrizione='valvola rotta', utilizzabile=False,
                                     luogo=self.porto, autista=self.salvo, dall_app=True)
        self.assertIsNone(d.intervento)  # semirimorchio senza macchina: nessuna richiesta in Manutenzione
        self.assertEqual(lg.fermo(self.sr1), d)
        self.assertIsNone(lg.fermo(self.sr1, self._t(2, 10)))  # prima del danno non era fermo
        self.assertIn('non utilizzabile: valvola rotta del 03/12', tr.blocchi_mezzo(self.sr1, date(2026, 12, 4)))
        self.assertEqual(lg.dove_successo(d)['testo'], 'Tra il ✓ (Salvo, mer 02/12) e il danno è stato lasciato solo a Porto di Catania: il danno è successo lì.')
        self.assertEqual(lg.testo_danno(d), 'XA101SR: Salvo ha segnalato «valvola rotta» a Porto di Catania · non utilizzabile')
        self.assertEqual(lg.danni_aperti(), [d])
        r = lg.segna_riparato(d, self.ufficio, self._t(4, 12))
        self.assertEqual((r.tipo, r.danno, lg.fermo(self.sr1, self._t(5, 10)), lg.danni_aperti()), ('RIPARATO', d, None, []))
        # un trattore collegato a una macchina: il danno apre la richiesta in Manutenzione, chiusa quando l'officina la completa
        tr1 = MezzoTrasporto.objects.get(targa='TR001')
        tr1.macchina = Macchina.objects.create(codice='TR001', nome='Trattore TR001', luogo='PIAZZALE', tipo='MEZZO')
        tr1.save()
        i = lg.registra_evento_mezzo(tr1, 'INCIDENTE', self._t(3, 15), descrizione='specchio', utilizzabile=False, chi=self.ufficio).intervento
        self.assertEqual((i.macchina_ferma, i.priorita, i.tipo), (True, Intervento.Priorita.ALTA, Intervento.Tipo.GUASTO))
        self.assertIsNotNone(lg.fermo(tr1))
        i.stato = Intervento.Stato.COMPLETATA
        i.completata_il = self._t(4, 9)
        i.save()
        self.assertIsNone(lg.fermo(tr1))
        self.assertEqual(EventoMezzo.objects.filter(tipo='INCIDENTE').get().aperto, False)

    def test_bollini_e_barra_rossa(self):
        from . import logistica as lg
        self._storia()
        lg.registra_evento_mezzo(self.sr1, 'IN_ORDINE', self._t(2, 9), autista=self.salvo)
        lg.registra_evento_mezzo(self.sr1, 'DANNO', self._t(2, 10), descrizione='graffio', utilizzabile=True)  # stessa mezza giornata: vince il danno
        lg.registra_evento_mezzo(self.sr2, 'DANNO', self._t(3, 8), descrizione='piede', utilizzabile=False)
        tr1 = MezzoTrasporto.objects.get(targa='TR001')
        lg.registra_evento_mezzo(tr1, 'IN_ORDINE', self._t(1, 7))
        g = lg.nel_tempo(date(2026, 11, 30), ora=self._t(4, 10))
        righe = {r['mezzo'].targa: r for r in g['righe']}
        self.assertEqual(list(righe), ['XA101SR', 'XA102SR', 'TR001'])  # il trattore compare perché ha una presa in consegna
        b = righe['XA101SR']['bolli']
        self.assertEqual([(x['col'], x['tipo'], x['segno']) for x in b], [(5, 'danno', '!')])
        self.assertIn('Preso in consegna', b[0]['titolo'])
        self.assertEqual([c['tipo'] for c in righe['XA102SR']['celle']][-2:], ['rotto', 'rotto'])  # da mercoledì non utilizzabile
        self.assertFalse(righe['TR001']['semirimorchio'])

    def test_pagine_danni(self):
        from .models import EventoMezzo
        from . import logistica as lg
        url = reverse('turni:tr_evento_mezzo', args=[self.sr1.pk])
        r = self.client.post(url, {'tipo': 'DANNO', 'torna': f'?sel={self.sr1.pk}'}, follow=True)
        self.assertContains(r, 'Scrivi cosa è danneggiato.')
        r = self.client.post(url, {'tipo': 'DANNO', 'descrizione': 'valvola', 'foto': SimpleUploadedFile('f.exe', b'x')}, follow=True)
        self.assertContains(r, 'La foto deve essere')
        r = self.client.post(url, {'tipo': 'DANNO', 'descrizione': 'valvola rotta', 'utilizzabile': 'no', 'luogo': self.porto.pk,
                                   'foto': SimpleUploadedFile('f.jpg', b'x'), 'torna': f'?sel={self.sr1.pk}'}, follow=True)
        d = EventoMezzo.objects.get()
        self.assertContains(r, 'avvisa l&#x27;officina')
        self.assertContains(r, 'valvola rotta')
        self.assertContains(r, 'Segna riparato')
        self.assertContains(r, 'sg-bollo danno')
        self.assertEqual(self.client.get(reverse('turni:tr_foto_mezzo', args=[d.pk, 1])).status_code, 200)
        self.assertEqual(self.client.get(reverse('turni:tr_foto_mezzo', args=[d.pk, 2])).status_code, 404)
        self.assertContains(r, 'XA101SR: L&#x27;ufficio ha segnalato «valvola rotta» a Porto di Catania · non utilizzabile')
        r = self.client.get(reverse('turni:tr_mezzi'))
        self.assertContains(r, 'Fermo · danno')
        r = self.client.post(reverse('turni:tr_riparato', args=[d.pk]), {'torna': f'?sel={self.sr1.pk}'}, follow=True)
        self.assertContains(r, 'danno chiuso')
        self.assertEqual(lg.danni_aperti(), [])
        # un trattore senza righe nel tempo si apre lo stesso dal link
        tr1 = MezzoTrasporto.objects.get(targa='TR001')
        r = self.client.get(reverse('turni:tr_semirimorchi'), {'sel': tr1.pk})
        self.assertContains(r, 'Segna un danno o «in ordine»')
        self.assertNotContains(r, 'Segna uno spostamento')


class LogisticaBozza(TestCase):
    """Logistica step 7 (richiesta #79): la bozza della settimana, conferma voce per voce, «Non va» e ricalcolo."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal

        from .models import Carico, Prodotto, Vettore
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.nino = Dipendente.objects.create(nome='ROSSI NINO', mansione='AUTISTA')
        cls.salvo = Dipendente.objects.create(nome='BIANCO SALVO', mansione='AUTISTA')
        cls.sede = LuogoTrasporti.objects.create(nome='Sarco · Marsala', tipo='SEDE', latitudine=Decimal('37.80'), longitudine=Decimal('12.44'))
        cls.marsala = LuogoTrasporti.objects.create(nome='Vetreria del Sud · Marsala', tipo='VETRERIA', latitudine=Decimal('37.79'), longitudine=Decimal('12.47'))
        cls.agrigento = LuogoTrasporti.objects.create(nome='Piattaforma Agrigento', tipo='PIATTAF', giorni_apertura='1234',
                                                      latitudine=Decimal('37.31'), longitudine=Decimal('13.58'))
        cls.sabbia = Prodotto.objects.create(nome='Sabbia di vetro', natura='MPS', rifiuto=False, mezzi_ammessi='VASCA,CISTERNA', mezzo_preferito='VASCA')
        cls.rottame = Prodotto.objects.create(nome='Rottame di vetro', natura='IN', mezzi_ammessi='VASCA,AUTOCARRO')
        cls.tr1 = MezzoTrasporto.objects.create(targa='TR001', tipo='TRATTORE')
        cls.tr2 = MezzoTrasporto.objects.create(targa='TR002', tipo='TRATTORE')
        cls.v1 = MezzoTrasporto.objects.create(targa='XA105SR', tipo='SEMIRIM', carica='vasca')
        cls.v2 = MezzoTrasporto.objects.create(targa='XA106SR', tipo='SEMIRIM', carica='vasca')
        cls.silos = MezzoTrasporto.objects.create(targa='XA107SL', tipo='SEMIRIM', carica='silos')
        cls.rossi = Vettore.objects.create(nome='Trasporti Rossi', accordo='CONTRATTO', tratte='Agrigento, Licata')
        Vettore.objects.create(nome='Autotrasporti Spot', accordo='SPOT')
        cls.lun = date(2026, 12, 7)
        for _ in range(2):
            Carico.objects.create(verso='OUT', luogo=cls.marsala, prodotto=cls.sabbia, giorno=cls.lun, quantita_t=Decimal('29'))
        Carico.objects.create(verso='IN', luogo=cls.agrigento, prodotto=cls.rottame, giorno=cls.lun)

    def setUp(self):
        self.client.force_login(self.ufficio)

    def test_bozza_regole_e_ricalcolo(self):
        from . import bozza as bz
        from .models import Carico, EccezioneProdotto, Servizio, VoceBozza
        b = bz.prepara(self.lun, self.ufficio)
        voci = list(b.voci.order_by('pk'))
        self.assertEqual([(v.chi, v.mezzo, v.semirimorchio, v.tipo_mezzo) for v in voci[:2]],
                         [('Bianco Salvo', self.tr1, self.v1, 'VASCA'), ('Rossi Nino', self.tr2, self.v2, 'VASCA')])
        self.assertIn(['vasca per Sabbia di vetro: preferito per il prodotto', True], voci[0].regole)
        self.assertIn(['XA105SR è vuoto', True], voci[0].regole)
        rit = voci[2]  # Agrigento chiude il lunedì: martedì, quando Salvo è di nuovo libero
        self.assertEqual((rit.giorno, rit.vettore, rit.autista), (date(2026, 12, 8), None, self.salvo))
        self.assertEqual(rit.regole[0], ['spostato a martedì 8/12: richiesto per lunedì 7/12', False])
        self.assertEqual(bz.conteggi(b), {'tutte': 3, 'confermate': 0, 'da_guardare': 3, 'ricalcolate': 0, 'pronta': False})
        # «Non va» sul mezzo: l'app non ripropone la vasca e trova il silos
        nuova = bz.non_va(voci[0], 'MEZZO', 'Marsala vuole la sabbia nel silos', self.ufficio)
        self.assertEqual((nuova.stato, nuova.tipo_mezzo, nuova.semirimorchio, nuova.autista, nuova.sostituisce),
                         ('RIC', 'CISTERNA', self.silos, self.salvo, voci[0]))
        self.assertEqual(nuova.regole[0], ['ricalcolata dopo «Marsala vuole la sabbia nel silos»', True])
        self.assertTrue(bz.regola_possibile(nuova))
        bz.salva_regola(nuova)
        self.assertEqual(EccezioneProdotto.objects.get().mezzo, 'CISTERNA')
        self.assertFalse(bz.regola_possibile(nuova))
        # «Non va» sul giorno: va al giorno aperto dopo
        g = bz.non_va(rit, 'GIORNO', 'martedì il vettore non c\'è', self.ufficio)
        self.assertEqual(g.giorno, date(2026, 12, 9))
        # non si invia finché non sono tutte confermate
        self.assertIsNone(bz.invia(b, self.ufficio))
        for v in b.voci.exclude(stato='NO'):
            self.assertTrue(bz.conferma(v, self.ufficio))
        self.assertTrue(bz.conteggi(b)['pronta'])
        servizi, vettori, saltati = bz.invia(b, self.ufficio)
        self.assertEqual((servizi, vettori, len(saltati)), (3, 0, 3))  # gli autisti di prova non hanno l'app
        s = Servizio.objects.get(semirimorchio=self.silos)
        self.assertEqual((s.carico, s.scarico, s.autista, s.mezzo, s.data), (self.sede, self.marsala, self.salvo, self.tr1, self.lun))
        self.assertEqual(sorted(Carico.objects.values_list('stato', flat=True)), ['AFFIDATO'] * 3)
        self.assertEqual(Carico.objects.get(luogo=self.agrigento).giorno, date(2026, 12, 9))
        self.assertIsNone(bz.attuale(self.lun))
        self.assertEqual(VoceBozza.objects.filter(stato='NO').count(), 2)

    def test_mezzo_fermo_e_occupato(self):
        from . import bozza as bz
        from . import logistica as lg
        lg.registra_evento_mezzo(self.v1, 'DANNO', descrizione='piede', utilizzabile=False)
        Servizio = __import__('turni.models', fromlist=['Servizio']).Servizio
        Servizio.objects.create(data=self.lun, autista=self.salvo, mezzo=self.tr2)
        b = bz.prepara(self.lun)
        v = b.voci.order_by('pk')
        self.assertEqual((v[0].autista, v[0].semirimorchio), (self.nino, self.v2))  # XA105SR non utilizzabile, Salvo ha già un servizio
        self.assertEqual((v[1].autista, v[1].vettore), (None, self.rossi))  # il secondo: nessun autista libero, vettore con contratto
        self.assertIn(['autisti o mezzi Sarco già impegnati quel giorno', False], v[1].regole)

    def test_pagina(self):
        from .models import VoceBozza
        url = reverse('turni:tr_bozza')
        r = self.client.get(url, {'da': '2026-12-07'})
        self.assertContains(r, '3 carichi «Richiesto» in questa settimana')
        r = self.client.post(url, {'da': '2026-12-07', 'azione': 'prepara'}, follow=True)
        self.assertContains(r, 'Bozza pronta: 3 voci da confermare una per una.')
        self.assertContains(r, '✓ Confermo', count=3)
        self.assertContains(r, '0 di 3 confermate')
        v = VoceBozza.objects.order_by('pk').first()
        r = self.client.post(url, {'da': '2026-12-07', 'azione': 'non_va', 'voce': v.pk, 'motivo_tipo': 'MEZZO'}, follow=True)
        self.assertContains(r, 'Scrivi perché non va')
        r = self.client.post(url, {'da': '2026-12-07', 'azione': 'non_va', 'voce': v.pk, 'motivo_tipo': 'MEZZO', 'motivo': 'serve il silos'}, follow=True)
        self.assertContains(r, 'Ricalcolata: ora Bianco Salvo · TR001 + XA107SL')
        self.assertContains(r, 'Vale anche le prossime volte?')
        nuova = VoceBozza.objects.get(stato='RIC')
        r = self.client.post(url, {'da': '2026-12-07', 'azione': 'regola', 'voce': nuova.pk}, follow=True)
        self.assertContains(r, 'Regola salvata in Prodotti')
        r = self.client.post(url, {'da': '2026-12-07', 'azione': 'invia'}, follow=True)
        self.assertContains(r, 'Prima conferma tutte le voci')
        for x in VoceBozza.objects.exclude(stato='NO'):
            self.client.post(url, {'da': '2026-12-07', 'azione': 'conferma', 'voce': x.pk})
        r = self.client.post(url, {'da': '2026-12-07', 'azione': 'invia'}, follow=True)
        self.assertContains(r, 'Programma inviato: 3 servizi agli autisti Sarco')
        self.assertContains(r, 'già inviato dalla bozza')
        self.assertContains(self.client.get(reverse('turni:tr_pianificazione')), 'Bozza della settimana')

