"""PC · Personale (proposta A scelta da Giulia il 04/12/2026): inadempienze di ogni tipo nella scheda del dipendente."""
from datetime import timedelta
from io import BytesIO

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Dipendente, Inadempienza

C, T = Inadempienza.Categoria, Inadempienza.Tipo


class PaginaPersonale(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ufficio = User.objects.create_user('giulia', password='x')
        Dipendente.objects.create(nome='SPANO GIULIA', utente=cls.ufficio, ruolo_app='RESP_TURNI')
        cls.operaio = User.objects.create_user('operaio', password='x')
        cls.rossi = Dipendente.objects.create(nome='ROSSI MARIO', utente=cls.operaio)
        cls.oggi = timezone.localdate()

    def setUp(self):
        self.client.force_login(self.ufficio)

    def _nuova(self, tipo, giorni_fa=1, **k):
        return Inadempienza.objects.create(dipendente=self.rossi, data=self.oggi - timedelta(days=giorni_fa), tipo=tipo, **k)

    def test_la_categoria_segue_il_tipo(self):
        self.assertEqual(self._nuova(T.RITARDO).categoria, C.PRESENZE)
        self.assertEqual(self._nuova(T.PULIZIA_NON_IDONEA).categoria, C.PULIZIE)
        self.assertEqual(self._nuova(T.ALTRO, categoria=C.ANALISI).categoria, C.ANALISI)

    def test_gli_operai_non_entrano(self):
        self.client.force_login(self.operaio)
        r = self.client.get(reverse('turni:pc_personale'))
        self.assertRedirects(r, reverse('turni:home'), fetch_redirect_response=False)

    def test_nel_menu_del_pc(self):
        r = self.client.get(reverse('turni:pc'))
        self.assertContains(r, reverse('turni:pc_personale'))

    def test_scheda_con_il_riepilogo_di_tutti_i_tipi(self):
        self._nuova(T.RITARDO, nota='entrato alle 6:25')
        self._nuova(T.USCITA_ANTICIPATA)
        self._nuova(T.MANCATA_COMUNICAZIONE)
        self._nuova(T.GUASTO_NON_SEGNALATO)
        self._nuova(T.RITARDO, giorni_fa=200)  # fuori dai 90 giorni
        r = self.client.get(reverse('turni:pc_personale'), {'dip': self.rossi.pk})
        self.assertContains(r, 'Riepilogo per tipo')
        for nome in ('Presenze', 'Comunicazioni', 'Pulizie', 'Manutenzione', 'Produzione', 'Analisi', 'Altro'):
            self.assertContains(r, nome)
        self.assertContains(r, '1 ritardo · 1 uscita ant.')
        self.assertContains(r, 'Inadempienze · 4')
        self.assertContains(r, '“entrato alle 6:25”')
        # un anno: c'è anche quello vecchio
        r = self.client.get(reverse('turni:pc_personale'), {'dip': self.rossi.pk, 'periodo': '365'})
        self.assertContains(r, 'Inadempienze · 5')
        # filtro per categoria
        r = self.client.get(reverse('turni:pc_personale'), {'dip': self.rossi.pk, 'cat': 'MANUTENZIONE'})
        self.assertContains(r, 'Guasto non segnalato')
        self.assertNotContains(r, '“entrato alle 6:25”')

    def test_oltre_soglia(self):
        for _ in range(5):
            self._nuova(T.RITARDO)
        r = self.client.get(reverse('turni:pc_personale'), {'dip': self.rossi.pk})
        self.assertContains(r, 'Oltre soglia')

    def test_registra_inadempienza_a_mano(self):
        url = reverse('turni:pc_inadempienza', args=[self.rossi.pk])
        self.client.post(url, {'che_cosa': 'PRODUZIONE:FERMO_NON_REG', 'data': self.oggi.isoformat(), 'nota': '40 min Imp 1'})
        i = Inadempienza.objects.get()
        self.assertEqual((i.categoria, i.tipo, i.segnalata_da), (C.PRODUZIONE, T.FERMO_NON_REGISTRATO, self.ufficio))
        # Altro senza nota: no; tipo che non è della categoria: no; data nel futuro: no
        self.client.post(url, {'che_cosa': 'ANALISI:ALTRO', 'data': self.oggi.isoformat()})
        self.client.post(url, {'che_cosa': 'ANALISI:RITARDO', 'data': self.oggi.isoformat()})
        self.client.post(url, {'che_cosa': 'PRESENZE:RITARDO', 'data': (self.oggi + timedelta(days=1)).isoformat()})
        self.assertEqual(Inadempienza.objects.count(), 1)
        self.client.post(url, {'che_cosa': 'ANALISI:ALTRO', 'data': self.oggi.isoformat(), 'nota': 'campione perso'})
        self.assertEqual(Inadempienza.objects.get(nota='campione perso').categoria, C.ANALISI)

    def test_registra_provvedimento(self):
        a, b = self._nuova(T.RITARDO), self._nuova(T.ASSENZA)
        self.client.post(reverse('turni:pc_provvedimento', args=[self.rossi.pk]),
                         {'inadempienza': [a.pk, b.pk], 'provvedimento': 'Richiamo verbale', 'nota': 'parlato in ufficio'})
        a.refresh_from_db()
        self.assertEqual(a.provvedimento, 'Richiamo verbale · parlato in ufficio')
        self.assertEqual(Inadempienza.objects.filter(provvedimento_da=self.ufficio).count(), 2)
        r = self.client.get(reverse('turni:pc_personale'), {'dip': self.rossi.pk})
        self.assertContains(r, 'Provvedimento: <b>Richiamo verbale')

    def test_registro_di_tutti_ed_excel(self):
        import openpyxl

        self._nuova(T.RITARDO, nota='nota del ritardo')
        self._nuova(T.ERRORE_PRODUZIONE)
        r = self.client.get(reverse('turni:pc_personale_registro'))
        self.assertContains(r, '2 inadempienze di tutti i dipendenti')
        self.assertContains(r, 'Rossi Mario')
        r = self.client.get(reverse('turni:pc_personale_registro'), {'cat': 'PRESENZE'})
        self.assertContains(r, '1 inadempienza di tutti')
        r = self.client.get(reverse('turni:pc_personale_excel'))
        ws = openpyxl.load_workbook(BytesIO(r.content)).active
        self.assertEqual(ws.max_row, 3)
        self.assertEqual(ws['C1'].value, 'Categoria')
        self.assertIn('nota del ritardo', [c.value for c in ws['F']])

    def test_le_altre_linguette(self):
        for scheda in ('dati', 'competenze', 'turni', 'documenti'):
            r = self.client.get(reverse('turni:pc_personale'), {'dip': self.rossi.pk, 'scheda': scheda})
            self.assertEqual(r.status_code, 200, scheda)
