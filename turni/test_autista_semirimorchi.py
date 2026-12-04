"""App dell'autista: i quattro tasti dei semirimorchi Sarco (Logistica step 5, richiesta #77)."""
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import logistica as lg
from .models import Dipendente, LuogoTrasporti, MezzoTrasporto, MovimentoSemirimorchio, Prodotto, Settimana, Turno

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class TastiSemirimorchi(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.u_autista = User.objects.create_user('autista', password='x')
        cls.autista = Dipendente.objects.create(nome='VERDI PAOLO', mansione='AUTISTA', utente=cls.u_autista)
        oggi = timezone.localdate()
        sett = Settimana.objects.create(lunedi=oggi - timedelta(days=oggi.weekday()))
        Turno.objects.create(settimana=sett, dipendente=cls.autista, data=oggi, fascia='G', postazione='AUTISTA', ruolo='Aut')
        cls.u_operaio = User.objects.create_user('operaio', password='x')
        Dipendente.objects.create(nome='NERI ANNA', utente=cls.u_operaio)
        cls.semi = MezzoTrasporto.objects.create(targa='XA100AA', tipo='SEMIRIM')
        cls.semi2 = MezzoTrasporto.objects.create(targa='XA200BB', tipo='SEMIRIM')
        MezzoTrasporto.objects.create(targa='XA300CC', tipo='SEMIRIM', attivo=False)
        cls.cisterna = MezzoTrasporto.objects.create(targa='XA999ZZ', tipo='CISTERNA')
        cls.sede = LuogoTrasporti.objects.create(nome='Piazzale Nord', tipo='SEDE')
        cls.porto = LuogoTrasporti.objects.create(nome='Porto Uno', tipo='PORTO', sosta_gratuita_ore=48)
        cls.cliente = LuogoTrasporti.objects.create(nome='Vetreria Esempio', tipo='DEST')
        cls.prodotto = Prodotto.objects.create(nome='Sabbia di prova', natura='MPS')

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.client.force_login(self.u_autista)

    def _premi(self, cosa, **dati):
        return self.client.post(reverse('turni:autista_semirimorchio', args=[cosa]), dati)

    def _foto(self):
        return SimpleUploadedFile('ddt.jpg', b'\xff\xd8\xff\xe0' + b'0' * 100, content_type='image/jpeg')

    def test_i_quattro_tasti_nella_pagina(self):
        r = self.client.get(reverse('turni:autista'))
        for t in ('Semirimorchi Sarco', 'Ho caricato a…', 'Lascio il semirimorchio', 'Prendo il semirimorchio', 'Scaricato'):
            self.assertContains(r, t)
        self.assertContains(r, 'XA100AA')
        self.assertNotContains(r, 'XA300CC')  # non attivo
        self.assertContains(r, 'data-stato=', count=8)  # 4 fogli × i 2 semirimorchi attivi (la cisterna c'è solo in «Incidente in strada»)
        self.assertContains(r, 'data-sosta="48"')

    def test_ho_caricato_con_foto_ddt_obbligatoria(self):
        dati = {'semirimorchio': self.semi.pk, 'luogo': self.sede.pk, 'prodotto': self.prodotto.pk, 'quantita_t': '28,5',
                'destinazione': self.cliente.pk, 'numero_ddt': '123/26'}
        self._premi('caricato', **dati)
        self.assertFalse(MovimentoSemirimorchio.objects.exists())  # senza foto no
        self._premi('caricato', foto_ddt=self._foto(), **dati)
        mv = MovimentoSemirimorchio.objects.get()
        self.assertEqual((mv.azione, mv.autista, mv.dall_app, mv.numero_ddt), ('CARICATO', self.autista, True, '123/26'))
        self.assertEqual(float(mv.quantita_t), 28.5)
        self.assertTrue(mv.foto_ddt)
        st = lg.stato_semirimorchio(self.semi)
        self.assertTrue(st['pieno'])
        self.assertEqual(st['per_chi'], 'Vetreria Esempio')

    def test_lascio_al_porto_con_sosta_e_prendo_vede_cosa_c_e_dentro(self):
        lg.registra_movimento(self.semi, 'CARICATO', luogo=self.sede, prodotto=self.prodotto, quantita_t=20,
                              destinazione=self.cliente, numero_ddt='9', autista=self.autista,
                              quando=timezone.now() - timedelta(hours=3))
        # prima dell'ultimo movimento o nel futuro: no
        for ore in (-5, 3):
            self._premi('lascio', semirimorchio=self.semi.pk, luogo=self.porto.pk,
                        quando=(timezone.localtime() + timedelta(hours=ore)).strftime('%Y-%m-%dT%H:%M'))
        self.assertEqual(MovimentoSemirimorchio.objects.count(), 1)
        quando = (timezone.localtime() - timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M')
        r = self._premi('lascio', semirimorchio=self.semi.pk, luogo=self.porto.pk, quando=quando)
        r = self.client.get(r['Location'])
        self.assertContains(r, 'Sosta gratuita fino a')
        st = lg.stato_semirimorchio(self.semi)
        self.assertFalse(st['agganciato'])
        self.assertIsNotNone(st['fine_sosta'])
        # nella pagina, «Prendo» ha già cosa c'è dentro e dove va
        r = self.client.get(reverse('turni:autista'))
        self.assertContains(r, 'data-per="Vetreria Esempio"')
        self.assertContains(r, 'data-cosa="Sabbia di prova · 20')
        self._premi('prendo', semirimorchio=self.semi.pk, condizioni='ordine')
        self.assertTrue(lg.stato_semirimorchio(self.semi)['agganciato'])

    def test_scaricato_diventa_vuoto(self):
        lg.registra_movimento(self.semi, 'CARICATO', luogo=self.sede, prodotto=self.prodotto, quantita_t=20,
                              destinazione=self.cliente, numero_ddt='9', autista=self.autista)
        self._premi('scaricato', semirimorchio=self.semi.pk, luogo_testo='Vetreria, cancello 2')
        st = lg.stato_semirimorchio(self.semi)
        self.assertFalse(st['pieno'])
        self.assertEqual(st['per_chi'], '')  # agganciato, vuoto
        self._premi('lascio', semirimorchio=self.semi.pk, luogo=self.sede.pk)
        self.assertEqual(lg.stato_semirimorchio(self.semi)['per_chi'], 'disponibile')

    def test_controlli(self):
        self._premi('scaricato', semirimorchio=self.semi.pk)  # manca il luogo
        self._premi('lascio', semirimorchio=self.cisterna.pk, luogo=self.sede.pk)  # non è un semirimorchio
        self._premi('lascio', luogo=self.sede.pk)  # nessun semirimorchio
        self.assertFalse(MovimentoSemirimorchio.objects.exists())
        self.client.force_login(self.u_operaio)  # non autista
        r = self._premi('prendo', semirimorchio=self.semi.pk, condizioni='ordine')
        self.assertRedirects(r, reverse('turni:home'), fetch_redirect_response=False)
        self.assertFalse(MovimentoSemirimorchio.objects.exists())
