"""App dell'autista (Trasporti step 5, richiesta #62, 02/12/2026): timeline, tasti Carico/Scarico/Mezzo/Problema, notifiche."""
from datetime import time, timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import (ClienteTrasporti, Dipendente, DocumentoServizio, LuogoTrasporti, MezzoTrasporto, Notifica, PosizioneMezzo, Servizio,
                     Settimana, Turno)


class AppAutista(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.logistica = User.objects.create_user('logistica', password='x')
        Dipendente.objects.create(nome='BIANCHI LUCA', utente=cls.logistica, ruolo_app='RESP_TURNI', resp_logistica=True)
        cls.u_autista = User.objects.create_user('autista', password='x')
        cls.autista = Dipendente.objects.create(nome='RALLO GASPARE', mansione='AUTISTA', utente=cls.u_autista)
        cls.u_altro = User.objects.create_user('altro', password='x')
        cls.altro = Dipendente.objects.create(nome='ALAGNA GIUSEPPE', mansione='AUTISTA', utente=cls.u_altro)
        # la competenza di autista viene dal file turni: un turno nell'area Trasporti (o ruolo «Aut»)
        oggi = timezone.localdate()
        sett = Settimana.objects.create(lunedi=oggi - timedelta(days=oggi.weekday()))
        Turno.objects.create(settimana=sett, dipendente=cls.autista, data=oggi, fascia='G', postazione='AUTISTA', ruolo='Aut')
        Turno.objects.create(settimana=sett, dipendente=cls.altro, data=oggi - timedelta(days=3), fascia='G', postazione='IMP1',
                             ruolo='OdL', incarichi='IMP1/OdL AUTISTA/Aut')
        cls.u_operaio = User.objects.create_user('operaio', password='x')
        cls.operaio = Dipendente.objects.create(nome='ROSSI MARIO', mansione='AUTISTA', utente=cls.u_operaio)
        Turno.objects.create(settimana=sett, dipendente=cls.operaio, data=oggi, fascia='M', postazione='IMP1', ruolo='OdL')
        cls.camion = MezzoTrasporto.objects.create(targa='FH042MW', tipo='AUTOCARRO')
        cls.camion2 = MezzoTrasporto.objects.create(targa='GY056ST', tipo='TRATTORE')
        cls.semi = MezzoTrasporto.objects.create(targa='XA905ZL', tipo='CISTERNA')
        cls.porto = LuogoTrasporti.objects.create(nome='Porto di Palermo', tipo='PORTO')
        marsala = LuogoTrasporti.objects.create(nome='Sarco Marsala', tipo='SEDE')
        catania = LuogoTrasporti.objects.create(nome='Vetreria Catania', tipo='DEST')
        cliente = ClienteTrasporti.objects.create(nome='Vetreria')
        oggi, adesso = timezone.localdate(), timezone.now()
        cls.s1 = Servizio.objects.create(data=oggi, cliente=cliente, carico=marsala, scarico=catania, autista=cls.autista, mezzo=cls.camion,
                                         ora_carico=time(7, 30), ora_scarico=time(11, 40), cosa='Sabbia di vetro', inviato_il=adesso)
        cls.s2 = Servizio.objects.create(data=oggi, carico=catania, scarico=marsala, autista=cls.autista, mezzo=cls.camion,
                                         ora_carico=time(13, 30), ora_scarico=time(18, 0), inviato_il=adesso)
        # non ancora mandato dall'ufficio: l'autista non lo vede
        cls.s3 = Servizio.objects.create(data=oggi, carico=marsala, scarico=catania, autista=cls.autista, ora_carico=time(20, 0))

    def setUp(self):
        self.client.force_login(self.u_autista)

    def _premi(self, s, cosa, **dati):
        return self.client.post(reverse('turni:autista_azione', args=[s.pk, cosa]), dati)

    def test_pagina_con_timeline_e_prossima_tappa(self):
        r = self.client.get(reverse('turni:autista'))
        self.assertContains(r, '4 tappe')
        self.assertContains(r, 'Prossima tappa · carico')
        self.assertContains(r, 'Sarco Marsala')
        self.assertContains(r, 'FH042MW')
        self.assertContains(r, 'Carico</button>')
        self.assertContains(r, 'Cosa succede?')
        self.assertNotContains(r, f'?s={self.s3.pk}')  # non inviato
        # il tasto in Oggi
        r = self.client.get(reverse('turni:oggi'))
        self.assertContains(r, reverse('turni:autista'))

    def test_carico_e_scarico_con_posizione(self):
        self._premi(self.s1, 'carico', lat='37.799000', lon='12.437000')
        self.s1.refresh_from_db()
        # partito: In orario o In ritardo secondo l'arrivo stimato dal GPS (dipende dall'ora in cui gira il test)
        self.assertIn(self.s1.stato, ('IN_ORARIO', 'IN_RITARDO'))
        e =self.s1.eventi.get(tipo='CARICO')
        self.assertEqual((str(e.latitudine), str(e.longitudine)), ('37.799000', '12.437000'))
        self.assertEqual(e.autore, self.u_autista)
        # la posizione va anche tra quelle del mezzo (step 6), fonte APP
        pm = PosizioneMezzo.objects.get(servizio=self.s1)
        self.assertEqual((pm.mezzo, pm.fonte), (self.camion, 'APP'))
        r = self.client.get(reverse('turni:autista'))
        self.assertContains(r, 'Prossima tappa · scarico')
        self.assertContains(r, 'Vetreria Catania')
        self._premi(self.s1, 'scarico', lat='abc', lon='')  # posizione non data: si segna lo stesso
        self.s1.refresh_from_db()
        self.assertEqual(self.s1.stato, 'CONCLUSO')
        self.assertIsNone(self.s1.eventi.get(tipo='SCARICO').latitudine)
        # la prossima è il carico del secondo servizio
        r = self.client.get(reverse('turni:autista'))
        self.assertContains(r, self.s2.numero)
        # nella Dashboard del PC lo stato è già cambiato
        self.client.force_login(self.ufficio)
        r = self.client.get(reverse('turni:tr_dashboard') + f'?s={self.s1.pk}')
        self.assertContains(r, 'Concluso')

    def test_problema_avvisa_la_logistica_con_le_foto(self):
        foto = SimpleUploadedFile('ddt.jpg', b'\xff\xd8\xff fake', content_type='image/jpeg')
        r = self._premi(self.s1, 'problema', motivo='Mezzo fermo per più di 15 minuti', nota='Fila al cancello', foto_ddt=foto)
        self.assertRedirects(r, reverse('turni:autista') + f'?s={self.s1.pk}', fetch_redirect_response=False)
        self.s1.refresh_from_db()
        self.assertEqual(self.s1.stato, 'PROBLEMA')
        self.assertIn('Fila al cancello', self.s1.eventi.get(tipo='PROBLEMA').testo)
        self.assertEqual(DocumentoServizio.objects.get(servizio=self.s1).tipo, 'DDT')
        n = Notifica.objects.get(utente=self.logistica)
        self.assertIn(f'?s={self.s1.pk}', n.url)
        # motivo inventato: non passa
        self._premi(self.s2, 'problema', motivo='boh')
        self.s2.refresh_from_db()
        self.assertEqual(self.s2.stato, 'PROGRAMMATO')

    def test_mezzo_cambio_aggancio_sgancio(self):
        self._premi(self.s1, 'mezzo', tipo='camion', mezzo=self.camion2.pk, condizioni='ordine')
        self.s1.refresh_from_db()
        self.assertEqual(self.s1.mezzo, self.camion2)
        self._premi(self.s1, 'mezzo', tipo='aggancio', mezzo=self.semi.pk, condizioni='ordine')
        self.s1.refresh_from_db()
        self.assertEqual(self.s1.semirimorchio, self.semi)
        self._premi(self.s1, 'mezzo', tipo='sgancio', mezzo=self.semi.pk, luogo=self.porto.pk)
        testi = list(self.s1.eventi.filter(tipo='MEZZO').values_list('testo', flat=True))
        self.assertEqual(testi, ['Cambio camion: GY056ST al posto di FH042MW', 'Agganciato XA905ZL', 'Sganciato XA905ZL a Porto di Palermo'])

    def test_solo_l_autista_del_servizio(self):
        self.client.force_login(self.u_altro)
        self._premi(self.s1, 'carico')
        self.assertFalse(self.s1.eventi.exists())
        r = self.client.get(reverse('turni:autista') + f'?s={self.s1.pk}')
        self.assertContains(r, 'Nessun servizio per oggi')

    def test_notifiche_dell_ufficio_aprono_il_servizio(self):
        self.client.force_login(self.ufficio)
        self.client.post(reverse('turni:tr_intervieni', args=[self.s1.pk]), {'azione': 'scrivi', 'testo': 'Allo scarico chiedi di Mario'})
        self.client.post(reverse('turni:tr_intervieni', args=[self.s1.pk]), {'azione': 'ritardo', 'minuti': '30', 'motivo': 'Traffico', 'avvisa': ['autista']})
        url = reverse('turni:autista') + f'?s={self.s1.pk}'
        self.assertEqual(Notifica.objects.filter(utente=self.u_autista, url=url).count(), 2)
        self.client.force_login(self.u_autista)
        r = self.client.get(url)
        self.assertContains(r, 'scarico stimato alle 12:10')

    def test_solo_chi_ha_la_competenza_autista_nel_file_turni(self):
        from .autista import e_autista
        self.assertTrue(e_autista(self.autista))
        self.assertTrue(e_autista(self.altro))  # autista come secondo incarico
        self.assertFalse(e_autista(self.operaio))  # mansione scritta a mano, ma nel file turni non guida
        # anche con un servizio inviato, chi non è autista nel file turni non vede la sezione
        self.s1.autista = self.operaio
        self.s1.save()
        self.client.force_login(self.u_operaio)
        r = self.client.get(reverse('turni:oggi'))
        self.assertNotContains(r, reverse('turni:autista'))
        r = self.client.get(reverse('turni:autista'))
        self.assertRedirects(r, reverse('turni:home'), fetch_redirect_response=False)
        self._premi(self.s1, 'carico')
        self.assertFalse(self.s1.eventi.exists())
