"""App dell'autista: presa in consegna del mezzo («In ordine» / «Segna danni») e «Incidente in strada» (Logistica step 6, richiesta #78)."""
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import logistica as lg
from .models import (Dipendente, EventoMezzo, Intervento, LuogoTrasporti, Macchina, MezzoTrasporto, MovimentoSemirimorchio, Servizio,
                     Settimana, Turno)

MEDIA = tempfile.mkdtemp()


def foto(nome='danno.jpg', kb=1):
    return SimpleUploadedFile(nome, b'\xff\xd8\xff\xe0' + b'0' * (kb * 1024), content_type='image/jpeg')


@override_settings(MEDIA_ROOT=MEDIA)
class DanniDeiMezzi(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.u_autista = User.objects.create_user('autista', password='x')
        cls.autista = Dipendente.objects.create(nome='TESTA MARCO', mansione='AUTISTA', utente=cls.u_autista)
        oggi = timezone.localdate()
        sett = Settimana.objects.create(lunedi=oggi - timedelta(days=oggi.weekday()))
        Turno.objects.create(settimana=sett, dipendente=cls.autista, data=oggi, fascia='G', postazione='AUTISTA', ruolo='Aut')
        cls.u_operaio = User.objects.create_user('operaio', password='x')
        Dipendente.objects.create(nome='PROVA ANNA', utente=cls.u_operaio)
        cls.trattore = MezzoTrasporto.objects.create(targa='ZZ100TR', tipo='TRATTORE')
        cls.trattore.macchina = Macchina.objects.create(codice='ZZTR1', nome='Trattore di prova', luogo='PIAZZALE', tipo='MEZZO')
        cls.trattore.save()
        cls.camion = MezzoTrasporto.objects.create(targa='ZZ200CA', tipo='AUTOCARRO')
        cls.semi = MezzoTrasporto.objects.create(targa='ZZ001PR', tipo='SEMIRIM')
        cls.porto = LuogoTrasporti.objects.create(nome='Porto Esempio', tipo='PORTO', sosta_gratuita_ore=48)
        cls.sede = LuogoTrasporti.objects.create(nome='Piazzale Prova', tipo='SEDE')
        cls.s = Servizio.objects.create(data=oggi, carico=cls.sede, scarico=cls.porto, autista=cls.autista, mezzo=cls.camion)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.client.force_login(self.u_autista)

    def _mezzo(self, **dati):
        return self.client.post(reverse('turni:autista_azione', args=[self.s.pk, 'mezzo']), dati)

    def test_pagina_ha_la_scelta_e_l_incidente(self):
        r = self.client.get(reverse('turni:autista') + f'?s={self.s.pk}')
        for t in ('Incidente in strada', 'In ordine', 'Segna danni', 'Lo uso lo stesso', 'Non utilizzabile', 'Cosa è danneggiato'):
            self.assertContains(r, t)
        self.assertContains(r, 'name="condizioni"', count=6)  # cambio camion, aggancio, prendo: due scelte ciascuno
        self.assertContains(r, 'action="' + reverse('turni:autista_incidente'))

    def test_prendo_in_ordine_dove_l_ha_preso(self):
        lg.registra_movimento(self.semi, 'LASCIATO', luogo=self.porto, autista=self.autista, quando=timezone.now() - timedelta(hours=2))
        url = reverse('turni:autista_semirimorchio', args=['prendo'])
        self.client.post(url, {'semirimorchio': self.semi.pk})  # senza scelta: non passa
        self.assertEqual(MovimentoSemirimorchio.objects.count(), 1)
        self.assertFalse(EventoMezzo.objects.exists())
        self.client.post(url, {'semirimorchio': self.semi.pk, 'condizioni': 'ordine'})
        e = EventoMezzo.objects.get()
        self.assertEqual((e.tipo, e.mezzo, e.autista, e.dall_app, e.luogo), ('IN_ORDINE', self.semi, self.autista, True, self.porto))
        self.assertTrue(lg.stato_semirimorchio(self.semi)['agganciato'])

    def test_segna_danni_foto_obbligatoria_e_non_utilizzabile(self):
        dati = {'tipo': 'camion', 'mezzo': self.trattore.pk, 'condizioni': 'danni', 'danno_cosa': 'Specchietto rotto', 'utilizzabile': 'no'}
        self._mezzo(**dati)  # senza foto: niente, nemmeno il cambio camion
        self.s.refresh_from_db()
        self.assertEqual(self.s.mezzo, self.camion)
        self.assertFalse(EventoMezzo.objects.exists())
        self._mezzo(foto_danno=foto('danno.gif'), **dati)  # formato non ammesso
        self._mezzo(foto_danno=foto(kb=10 * 1024 + 1), **dati)  # oltre 10 MB
        self.assertFalse(EventoMezzo.objects.exists())
        self._mezzo(**{**dati, 'utilizzabile': ''}, foto_danno=foto())  # manca utilizzabile
        self.assertFalse(EventoMezzo.objects.exists())
        r = self._mezzo(foto_danno=foto(), foto_danno2=foto('seconda.HEIC'), lat='38.1', lon='13.3', **dati)
        e = EventoMezzo.objects.get()
        self.assertEqual((e.tipo, e.utilizzabile, e.descrizione), ('DANNO', False, 'Specchietto rotto'))
        self.assertTrue(e.foto and e.foto2)
        self.assertEqual(float(e.latitudine), 38.1)
        # collegato a una macchina: richiesta in Manutenzione, macchina ferma
        i = Intervento.objects.get()
        self.assertEqual(e.intervento, i)
        self.assertTrue(i.macchina_ferma)
        self.s.refresh_from_db()
        self.assertEqual(self.s.mezzo, self.trattore)
        self.assertIn('manutenzione', self.client.get(r['Location']).content.decode().lower())

    def test_aggancio_con_danno_lo_uso_lo_stesso(self):
        self._mezzo(tipo='aggancio', mezzo=self.semi.pk, condizioni='danni', danno_cosa='Telo strappato', utilizzabile='si',
                    foto_danno=foto('telo.png'))
        e = EventoMezzo.objects.get()
        self.assertEqual((e.mezzo, e.tipo, e.utilizzabile), (self.semi, 'DANNO', True))
        self.assertFalse(Intervento.objects.exists())  # non è collegato a una macchina
        # lo sgancio non chiede niente
        self._mezzo(tipo='sgancio', mezzo=self.semi.pk, luogo=self.porto.pk)
        self.assertEqual(EventoMezzo.objects.count(), 1)

    def test_incidente_in_strada_con_posizione(self):
        url = reverse('turni:autista_incidente')
        self.client.post(url, {'mezzo': self.camion.pk, 'danno_cosa': 'Paraurti', 'utilizzabile': 'si'})  # senza foto
        self.assertFalse(EventoMezzo.objects.exists())
        self.client.post(url, {'mezzo': self.camion.pk, 'danno_cosa': 'Paraurti', 'utilizzabile': 'si', 'foto_danno': foto(),
                               'lat': '37.9', 'lon': '12.5', 'luogo_testo': 'Strada di prova km 3'})
        e = EventoMezzo.objects.get()
        self.assertEqual((e.tipo, e.luogo_testo, e.dall_app), ('INCIDENTE', 'Strada di prova km 3', True))
        self.assertEqual(float(e.longitudine), 12.5)
        # chi non è autista non può
        self.client.force_login(self.u_operaio)
        r = self.client.post(url, {'mezzo': self.camion.pk, 'danno_cosa': 'x', 'utilizzabile': 'no', 'foto_danno': foto()})
        self.assertRedirects(r, reverse('turni:home'), fetch_redirect_response=False)
        self.assertEqual(EventoMezzo.objects.count(), 1)
