"""Regole del documento «Controllo app» confermate da Giulia il 13/11/2026."""

from datetime import timedelta
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import Dipendente, Mansione, Notifica, Pulizia, RuoloApp, Settimana, Straordinaria, Turno
from .pulizie import genera_pulizie


def foto():
    b = BytesIO()
    Image.new('RGB', (20, 20), 'red').save(b, 'JPEG')
    return SimpleUploadedFile('f.jpg', b.getvalue(), content_type='image/jpeg')


@override_settings(PUSH_SINCRONO=True)
class RegoleTest(TestCase):
    def setUp(self):
        self.oggi = timezone.localdate()
        self.sett = Settimana.objects.create(lunedi=self.oggi - timedelta(days=self.oggi.weekday()))

    def dip(self, nome, **campi):
        d = Dipendente.objects.create(nome=nome, **campi)
        d.utente = get_user_model().objects.create_user(nome.lower().replace(' ', '.'))
        d.save()
        return d

    def turno(self, d, fascia='1T', postazione='IMP1', ruolo='OdL', capoturno=False, posto='Impianto 1 · Operatore di Linea'):
        return Turno.objects.create(settimana=self.sett, dipendente=d, data=self.oggi, fascia=fascia, postazione=postazione,
                                    ruolo='CT' if capoturno else ruolo, capoturno=capoturno, posto=posto,
                                    incarichi=f'{postazione}/{"CT" if capoturno else ruolo}')

    def test_operaio_chiede_al_rp_che_approva_e_assegna(self):
        op = self.dip('ROSSI MARIO')
        self.turno(op)
        ct = self.dip('GALLI RINO')
        t_ct = self.turno(ct, capoturno=True, posto='Impianto 1 · Capo Turno')
        rp = self.dip('LOMBARDI GINO', resp_piazzale=True)
        self.client.force_login(op.utente)
        self.assertContains(self.client.get(reverse('turni:pulizie')), 'Richiedi pulizia')
        url = reverse('turni:richiedi_pulizia') + f'?area=IMP1&nota=Olio+sotto+il+nastro&giorno={self.oggi.isoformat()}&fascia=1T&durata=30'
        r = self.client.get(url)
        # tasto unico (01/12/2026): anche l'operaio sceglie a chi, ma la richiesta passa dal RP
        self.assertContains(r, 'Manda al Responsabile Piazzale')
        self.assertContains(r, 'A chi la assegni?')
        r = self.client.post(url, {'area': 'IMP1', 'giorno': self.oggi.isoformat(), 'fascia': '1T', 'durata': '30',
                                   'nota': 'Olio sotto il nastro', 'turno': t_ct.pk, 'foto': foto()}, follow=True)
        self.assertContains(r, 'Richiesta mandata al Responsabile Piazzale')  # si vede subito che è partita
        self.assertContains(r, 'Da approvare')
        s = Straordinaria.objects.get()
        self.assertEqual((s.tipo, s.stato, s.durata, s.proposta_a), (Straordinaria.Tipo.RICHIESTA, Straordinaria.Stato.ATTESA, 30, t_ct))
        self.assertTrue(Notifica.objects.filter(utente=rp.utente, titolo__startswith='🧹 Pulizia da confermare').exists())
        self.assertFalse(Pulizia.objects.filter(richiesta_da__isnull=False).exists())
        self.assertTrue(Notifica.objects.filter(utente=rp.utente, tipo='straordinaria', oggetto_id=s.pk).exists())
        # il RP la vede nella sua pagina, sceglie a chi darla (proposto il Capo Turno) e la approva
        self.client.force_login(rp.utente)
        self.assertContains(self.client.get(reverse('turni:pulizie_piazzale')), 'Richieste da approvare')
        r = self.client.get(reverse('turni:richiesta_rp', args=[s.pk]))
        self.assertContains(r, f'value="{t_ct.pk}" selected')
        self.client.post(reverse('turni:richiesta_rp', args=[s.pk]), {'azione': 'approva', 'turno': t_ct.pk})
        p = t_ct.pulizie.get()
        self.assertIn('Olio sotto il nastro', p.nota)
        self.assertEqual(p.durata, 30)
        self.assertTrue(p.foto_richiesta)
        self.assertTrue(Notifica.objects.filter(utente=op.utente, titolo__contains='approvata').exists())
        # archivio «Richieste di pulizia» (25/11/2026): la vedono tutti, una volta sola, con lo stato
        s.refresh_from_db()
        self.assertEqual(s.pulizia, p)
        self.client.force_login(ct.utente)
        r = self.client.get(reverse('turni:richieste_pulizia'))
        self.assertContains(r, 'Olio sotto il nastro', count=1)
        self.assertContains(r, 'assegnata a Galli Rino')

    def test_rp_rifiuta_e_chi_chiede_viene_avvisato(self):
        op = self.dip('ROSSI MARIO')
        rp = self.dip('LOMBARDI GINO', resp_piazzale=True)
        from .pulizie import chiedi_al_rp

        s = chiedi_al_rp(op.utente, Straordinaria.Tipo.STRAORDINARIA, 'IMP2', self.oggi, '2T', 'Lavaggio tramoggia')
        self.client.force_login(rp.utente)
        self.client.post(reverse('turni:richiesta_rp', args=[s.pk]), {'azione': 'rifiuta', 'nota': 'Già fatta ieri'})
        s.refresh_from_db()
        self.assertEqual(s.stato, Straordinaria.Stato.RIFIUTATA)
        self.assertTrue(Notifica.objects.filter(utente=op.utente, testo__contains='Già fatta ieri').exists())

    def test_il_rp_assegna_direttamente(self):
        rp = self.dip('LOMBARDI GINO', resp_piazzale=True)
        op = self.dip('ROSSI MARIO')
        t = self.turno(op)
        self.client.force_login(rp.utente)
        url = reverse('turni:richiedi_pulizia') + f'?area=IMP1&nota=Nastro&giorno={self.oggi.isoformat()}&fascia=1T&durata=0'
        self.assertContains(self.client.get(url), 'A chi la assegni?')
        self.client.post(url, {'area': 'IMP1', 'nota': 'Nastro', 'giorno': self.oggi.isoformat(), 'fascia': '1T', 'durata': '0',
                               'turno': t.pk})  # foto facoltativa (01/12/2026)
        self.assertTrue(t.pulizie.get().straordinaria)
        self.assertFalse(Straordinaria.objects.exists())
        # finisce nell'archivio delle richieste, non nel Calendario generale (25/11/2026)
        self.assertContains(self.client.get(reverse('turni:richieste_pulizia')), 'assegnata a Rossi Mario')
        self.client.force_login(get_user_model().objects.create_user('uff.prova', is_staff=True))
        self.assertNotContains(self.client.get(reverse('turni:calendario')), '🧹')

    def test_x_e_y_non_fanno_pulizie(self):
        """01/12/2026: a X e Y non si assegnano pulizie; il collega nello stesso turno ha la sua, se ci sono solo loro niente."""
        x, y, genna = self.dip('X'), self.dip('Y'), self.dip('GENNA FRANCESCO')
        tx = self.turno(x, '2T', 'SUPERBI', posto='Sabbia · Operatore di Linea')
        tg = self.turno(genna, '2T', 'SUPERBI', posto='Sabbia · Operatore di Linea')
        ty = self.turno(y, '1T', 'SUPERBI', posto='Sabbia · Operatore di Linea')
        for t in (tx, tg, ty):
            genera_pulizie(t)
        self.assertFalse(tx.pulizie.exists())
        self.assertFalse(ty.pulizie.exists())
        self.assertTrue(tg.pulizie.filter(elemento__nome='Generiche Sabbia').exists())

    def test_ottiche_solo_il_capo_turno(self):
        a = self.dip('ROSSI MARIO', livello_mo=1)
        ta = self.turno(a)
        man = self.dip('NERI UGO', mansione=Mansione.MANUTENTORE)
        self.turno(man, ruolo='Man', postazione='MANUT', posto='Manutenzione · Manutentore')
        genera_pulizie(ta)
        p = ta.pulizie.get(elemento__nome='Macchine ottiche - metà turno')
        url = reverse('turni:pulizia_voce', args=[p.pk])
        for chi in (a, man):
            self.client.force_login(chi.utente)
            self.assertNotContains(self.client.get(url), 'value="iniziata"')  # il tasto (il nome resta nelle istruzioni)
            self.client.post(url, {'azione': 'iniziata'})
        p.refresh_from_db()
        self.assertIsNone(p.iniziata_il)
        ct = self.dip('GALLI RINO')
        self.turno(ct, capoturno=True, posto='Impianto 1 · Capo Turno')
        self.client.force_login(ct.utente)
        self.assertContains(self.client.get(url), 'value="iniziata"')

    def test_ufficio_non_verifica_ne_convalida(self):
        u = get_user_model().objects.create_user('ufficio.prova', is_staff=True)
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse('turni:capoturno')).status_code, 403)
        self.assertEqual(self.client.get(reverse('turni:pulizie_piazzale')).status_code, 403)
        r = self.client.get(reverse('turni:pulizie'))
        self.assertNotContains(r, 'Da convalidare')
        self.assertNotContains(r, 'Da verificare')
        self.assertContains(r, 'Calendario pulizie')

    def test_da_verificare_righe_apribili_e_in_attesa_del_rp(self):
        a = self.dip('ROSSI MARIO')
        ta = self.turno(a)
        genera_pulizie(ta)
        ct = self.dip('GALLI RINO')
        self.turno(ct, capoturno=True, posto='Impianto 1 · Capo Turno')
        self.client.force_login(ct.utente)
        r = self.client.get(reverse('turni:capoturno'))
        self.assertContains(r, '<h1>Da verificare</h1>')
        self.assertContains(r, reverse('turni:pulizia_voce', args=[ta.pulizie.first().pk]))
        p = ta.pulizie.first()
        p.stato, p.ok_capoturno_il = Pulizia.Stato.FATTA, timezone.now()
        p.save()
        self.assertContains(self.client.get(reverse('turni:capoturno')), 'In attesa del RP')

    def test_operaio_impianto_1_senza_pulizia_aggiuntiva(self):
        a = self.dip('ROSSI MARIO')
        self.turno(a)
        self.client.force_login(a.utente)
        self.assertNotContains(self.client.get(reverse('turni:pulizie')), 'Pulizia aggiuntiva completata')
        b = self.dip('COSTA DINO')
        self.turno(b, postazione='IMP2', posto='Impianto 2 - I · Operatore di Linea')
        self.client.force_login(b.utente)
        self.assertContains(self.client.get(reverse('turni:pulizie')), 'Pulizia aggiuntiva completata')

    def test_turni_di_tutti_per_dipendente_e_per_area(self):
        a = self.dip('ROSSI MARIO')
        self.turno(a)
        ct = self.dip('GALLI RINO')
        self.turno(ct, capoturno=True, posto='Impianto 1 · Capo Turno')
        self.client.force_login(a.utente)
        r = self.client.get(reverse('turni:settimana_tutti'))
        self.assertContains(r, 'Per Dipendente')
        self.assertContains(r, '1T · Imp 1 · CT')  # aree abbreviate (Giulia, 22/11/2026)
        self.assertContains(r, 'vp-io')
        r = self.client.get(reverse('turni:settimana_tutti') + '?vista=area')
        self.assertContains(r, 'title="Impianto 1">Imp 1</th>', count=1)  # sigla, nome intero nel suggerimento
        self.assertContains(r, '<td class="vp-ruolo">CT</td>')

    def test_direzione_e_amministrazione_home_ufficio(self):
        d = self.dip('SANTORO ANTONIO', ruolo_app=RuoloApp.DIREZIONE)
        self.client.force_login(d.utente)
        r = self.client.get(reverse('turni:home'))
        self.assertContains(r, 'hu-sezione')
        self.assertContains(r, reverse('turni:calendario'))  # eventi di tutti
        self.assertContains(r, reverse('turni:riunioni'))
        amm = self.dip('SPINA ALICE', ruolo_app=RuoloApp.AMMINISTRAZIONE)
        self.client.force_login(amm.utente)
        r = self.client.get(reverse('turni:home'))
        self.assertContains(r, 'hu-sezione')
        self.assertNotContains(r, reverse('turni:accessi'))
        self.assertNotContains(r, reverse('turni:importa'))

    def test_archivio_torna_alla_home(self):
        a = self.dip('ROSSI MARIO')
        self.client.force_login(a.utente)
        r = self.client.get(reverse('turni:archivio'))
        self.assertContains(r, f'class="tasto-indietro" href="{reverse("turni:home")}"')

    def test_tre_tasti_del_rp_non_idonea_rosso_pastello(self):
        rp = self.dip('LOMBARDI GINO', resp_piazzale=True)
        a = self.dip('COSTA DINO')
        t = self.turno(a, postazione='IMP2', posto='Impianto 2 - I · Operatore di Linea')
        genera_pulizie(t)
        p = t.pulizie.first()
        p.stato, p.fatta_il = Pulizia.Stato.FATTA, timezone.now()
        p.save()
        self.client.force_login(rp.utente)
        r = self.client.get(reverse('turni:pulizie_piazzale'))
        self.assertContains(r, 'class="cv-tasto rosso-chiaro" data-modo="nonidonea">Non idonea</button>')
        self.assertNotContains(r, 'value="rifare"')


class RuoliAccessoTest(TestCase):
    """Gestione accessi: Responsabile Impianto, Responsabile Piazzale, OdL, Ufficio (Giulia, 13/11 e 25/11/2026)."""

    def test_competenze_dal_file_turni(self):
        """Chi negli ultimi due mesi ha fatto il manutentore o l'autista nel file turni risponde a quelle richieste."""
        from datetime import timedelta

        from django.utils import timezone

        from .models import Settimana, Turno
        from .richieste import ha_mansione

        d = Dipendente.objects.create(nome='BIANCHI LUCA')
        oggi = timezone.localdate()
        s = Settimana.objects.create(lunedi=oggi - timedelta(days=oggi.weekday()))
        Turno.objects.create(settimana=s, dipendente=d, data=oggi, fascia='1T', postazione='MANUT', ruolo='Man',
                             incarichi='MANUT/Man IMP1/Aut')
        self.assertTrue(ha_mansione(d, 'MANUTENTORE'))
        self.assertTrue(ha_mansione(d, 'AUTISTA'))
        self.assertFalse(ha_mansione(d, 'ANALISTA'))

    def setUp(self):
        hr = Dipendente.objects.create(nome='ANCORA MARTA', ruolo_app=RuoloApp.RESP_TURNI)
        hr.utente = get_user_model().objects.create_user('hr.prova', is_staff=True)
        hr.save()
        self.client.force_login(hr.utente)

    def attiva(self, nome, ruolo, ufficio=''):
        d = Dipendente.objects.create(nome=nome)
        self.client.post(reverse('turni:accessi'), {'azione': 'attiva', 'dipendente': d.pk, 'ruolo': ruolo, 'ufficio': ufficio})
        d.refresh_from_db()
        return d

    def test_ruoli(self):
        r = self.client.get(reverse('turni:accessi'))
        # dal 25/11/2026: RI, RP, OdL, Ufficio; le altre competenze arrivano dal file turni
        for testo in ('>Responsabile Impianto<', '>Responsabile Piazzale<', '>OdL<', '>Ufficio<'):
            self.assertContains(r, testo)
        self.assertNotContains(r, '>Manutentore<')
        self.assertNotContains(r, 'Quale ufficio')
        ri = self.attiva('MARINO LEO', 'RI')
        self.assertTrue(ri.resp_impianto)
        self.assertTrue(ri.utente.is_staff)  # il RI ha le funzioni dell'ufficio
        self.assertTrue(ri.utente.has_perm('turni.approva_richieste'))
        self.client.force_login(ri.utente)
        self.assertEqual(self.client.get(reverse('turni:accessi')).status_code, 200)
        self.assertEqual(self.client.get(reverse('turni:importa')).status_code, 200)
        self.assertContains(self.client.get(reverse('turni:home')), 'Gestione accessi')  # home dell'ufficio
        self.client.force_login(Dipendente.objects.get(nome='ANCORA MARTA').utente)
        self.assertTrue(self.attiva('LOMBARDI GINO', 'RP').resp_piazzale)
        op = self.attiva('ROSSI MARIO', 'OPERAIO')
        self.assertEqual((op.ruolo_app, op.resp_impianto, op.resp_piazzale), ('OPERAIO', False, False))
        uff = self.attiva('VERDI ANNA', 'UFFICIO')
        self.assertEqual((uff.ruolo_app, uff.ruolo_accesso), ('RESP_TURNI', 'Ufficio'))
        self.assertTrue(uff.utente.is_staff)
        # chi è già direzione resta direzione
        d = Dipendente.objects.create(nome='SANTORO ANTONIO', ruolo_app=RuoloApp.DIREZIONE)
        self.client.post(reverse('turni:accessi'), {'azione': 'attiva', 'dipendente': d.pk, 'ruolo': 'UFFICIO'})
        d.refresh_from_db()
        self.assertEqual(d.ruolo_app, 'DIREZIONE')
