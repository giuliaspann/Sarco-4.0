from decimal import Decimal
from datetime import datetime, time, timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Fascia(models.TextChoices):
    MATTINA = '1T', '1° turno'
    POMERIGGIO = '2T', '2° turno'
    NOTTE = 'N', 'Notturno'
    GIORNALIERO = 'G', 'Giornaliero'
    RIPOSO = 'RIP', 'Riposo'
    FERIE = 'FERIE', 'Ferie'
    FESTA = 'FESTA', 'Festa'
    PERMESSO = 'CP', 'Permesso'
    MALATTIA = 'MAL', 'Malattia'  # area «Malattia» (MAL) del file turni (Giulia, 01/12/2026)
    ALTRO = 'ALTRO', 'Altro'


# Fasce in cui la persona lavora (e quindi ha pulizie a fine turno)
FASCE_LAVORATIVE = {Fascia.MATTINA, Fascia.POMERIGGIO, Fascia.NOTTE, Fascia.GIORNALIERO, Fascia.ALTRO}


class Postazione(models.TextChoices):
    IMP1 = 'IMP1', 'Impianto 1'
    # i nomi delle aree come nel foglio «Nomi e sigle» del file turni (Giulia, 23/11/2026)
    IMP2 = 'IMP2', 'Impianto 2 - Incolore'
    ANALISI = 'ANALISI', 'Laboratorio Analisi'
    SUPERBI = 'SUPERBI', 'Sabbia'  # prima «Sabbia - Superbi» (Giulia, 23/11/2026)
    MULINO = 'MULINO', 'Mulino'
    BARROTTI = 'BARROTTI', 'Impianto 2 - Scarto'  # prima «Impianto 2 - Barrotti»
    PALISTA = 'PALISTA', 'Palista'
    METALLI = 'METALLI', 'Metalli'
    SABBIA = 'SABBIA', 'Granella'  # prima «Sabbia - Sarco»
    PIAZZALE = 'PIAZZALE', 'Piazzale'
    AUTISTA = 'AUTISTA', 'Trasporti'
    MANUT = 'MANUT', 'Officina'  # l'area prima si chiamava «Manutenzione»
    UFFICIO = 'UFFICIO', 'Ufficio'
    ROTOVAGLIO = 'ROTOVAGLIO', 'Rotovaglio'
    MAGAZZINO = 'MAGAZZINO', 'Magazzino'


# Orari dei turni (dal foglio dell'ufficio)
ORARI = {
    Fascia.MATTINA: '06:00–14:00',
    Fascia.POMERIGGIO: '14:00–22:00',
    Fascia.GIORNALIERO: '08:00–13:00 · 14:30–17:30',
    Fascia.NOTTE: '22:00–06:00',
}

# Le pulizie si fanno negli ultimi 30 minuti del turno (il giornaliero a fine giornata)
ORARI_PULIZIE = {
    Fascia.MATTINA: '13:30–14:00',
    Fascia.POMERIGGIO: '21:30–22:00',
    Fascia.GIORNALIERO: '17:00–17:30',
    Fascia.NOTTE: '05:30–06:00',
}


class Mansione(models.TextChoices):
    OPERAIO = 'OPERAIO', 'Operaio'
    MANUTENTORE = 'MANUTENTORE', 'Manutentore'
    PALISTA = 'PALISTA', 'Palista'
    AUTISTA = 'AUTISTA', 'Autista'
    PIAZZALE = 'PIAZZALE', 'Piazzale'
    UFFICIO = 'UFFICIO', 'Ufficio'
    ANALISTA = 'ANALISTA', 'Analista laboratorio'  # vede il tasto "Analisi"


class RuoloApp(models.TextChoices):
    OPERAIO = 'OPERAIO', 'Dipendente'
    DIREZIONE = 'DIREZIONE', 'Direzione'
    RESP_TURNI = 'RESP_TURNI', 'Responsabile turni'
    AMMINISTRAZIONE = 'AMMINIS', 'Amministrazione'  # come l'ufficio, senza le funzioni HR (Giulia, 13/11/2026)


class Dipendente(models.Model):
    nome = models.CharField('nome come nel file turni', max_length=100, unique=True)
    utente = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='dipendente'
    )
    attivo = models.BooleanField(default=True)
    tutor = models.CharField('tutor (apprendisti)', max_length=200, blank=True)
    # Il file turni non la dice: la imposta l'ufficio (serve per cercare manutentori o palisti)
    # una o più, separate da virgola (es. "OPERAIO,PALISTA")
    mansione = models.CharField(max_length=80, default=Mansione.OPERAIO)
    # cosa può fare nell'app: la direzione è in tutte le chat e ne vede lo storico completo,
    # il responsabile turni ha le pagine dell'ufficio
    ruolo_app = models.CharField('ruolo nell\'app', max_length=12, choices=RuoloApp.choices, default=RuoloApp.OPERAIO)
    qualifica = models.CharField('ruolo in azienda', max_length=150, blank=True)
    # foto profilo (cerchietto in Area personale, barra in basso, "storie" di Oggi)
    foto = models.ImageField('foto profilo', upload_to='profili/', blank=True)
    # anagrafica dell'ufficio (Giulia, 11/11/2026)
    data_nascita = models.DateField('data di nascita', null=True, blank=True)
    data_assunzione = models.DateField('data di assunzione', null=True, blank=True)
    # competenza macchine ottiche dal foglio «Elenco Dipendenti, Aree e Orari», colonna MO: 1 = prima scelta, 2 = seconda
    livello_mo = models.PositiveSmallIntegerField('macchine ottiche (MO)', null=True, blank=True, choices=[(1, '1 · prima scelta'), (2, '2 · seconda scelta')])
    # incarichi per la manutenzione
    resp_manutenzione = models.BooleanField('responsabile manutenzione', default=False)
    # assegna le pulizie della notte ai Capi Turno, convalida il piazzale, decide la pulizia generale dell'Impianto 2
    resp_piazzale = models.BooleanField('responsabile piazzale', default=False)
    # può chiedere pulizie a chiunque (con il responsabile piazzale)
    resp_impianto = models.BooleanField('responsabile impianto', default=False)
    acquisti = models.BooleanField('ordina i ricambi (acquisti)', default=False)
    # riceve gli avvisi dei Trasporti (ritardi, problemi): step 4, Giulia 02/12/2026
    resp_logistica = models.BooleanField('responsabile logistica', default=False)
    # Il PIN è corto: dopo troppi tentativi sbagliati l'accesso si blocca per un po'
    tentativi_falliti = models.PositiveSmallIntegerField(default=0, editable=False)
    bloccato_fino = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name_plural = 'dipendenti'
        ordering = ['nome']

    def __str__(self):
        return self.nome

    @property
    def mansioni(self):
        return [m for m in self.mansione.split(',') if m]

    @property
    def ruolo_accesso(self):
        from .accessi import ruolo_accesso

        return ruolo_accesso(self)

    @property
    def mansioni_display(self):
        nomi = dict(Mansione.choices)
        return ' e '.join(nomi.get(m, m) for m in self.mansioni)

    @property
    def nome_breve(self):
        return self.nome.title().replace("'", "’")


class Settimana(models.Model):
    lunedi = models.DateField(unique=True)
    file_originale = models.CharField(max_length=255, blank=True)
    foglio = models.CharField(max_length=50, blank=True)
    caricata_il = models.DateTimeField(auto_now=True)
    caricata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    pubblicata = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = 'settimane'
        ordering = ['-lunedi']

    def __str__(self):
        return f'Dal {self.lunedi:%d/%m/%Y} al {self.domenica:%d/%m/%Y}'

    @property
    def domenica(self):
        return self.lunedi + timedelta(days=6)

    @property
    def giorni(self):
        return [self.lunedi + timedelta(days=i) for i in range(7)]


class NotaSettimana(models.Model):
    """Le righe a lato della tabella: ferie, richieste, promemoria."""

    settimana = models.ForeignKey(Settimana, on_delete=models.CASCADE, related_name='note')
    riferimento = models.CharField('settimana n.', max_length=50, blank=True)
    dipendente = models.CharField(max_length=100, blank=True)
    testo = models.CharField(max_length=500)
    ordine = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['ordine']

    def __str__(self):
        return f'{self.dipendente}: {self.testo}'


class Turno(models.Model):
    settimana = models.ForeignKey(Settimana, on_delete=models.CASCADE, related_name='turni')
    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='turni')
    data = models.DateField()
    codice = models.CharField('codice originale', max_length=60, blank=True)
    fascia = models.CharField(max_length=10, choices=Fascia.choices)
    postazione = models.CharField(max_length=10, choices=Postazione.choices, blank=True)
    capoturno = models.BooleanField(default=False)
    # Dal foglio "Layout Turni": sigla del ruolo (CT, OdL, Pal, Man, Aut…) e posto completo,
    # es. "Impianto 1 · Operatore di Linea" o, con due posti nello stesso turno, "… + Sabbia - Sarco · Operatore di Linea"
    ruolo = models.CharField(max_length=10, blank=True)
    posto = models.CharField(max_length=200, blank=True)
    # tutti gli incarichi del turno, "postazione/ruolo" separati da spazio (es. "IMP1/CT IMP1/Pal"):
    # chi è Capo Turno e palista riceve le pulizie di tutti e due
    incarichi = models.CharField(max_length=200, blank=True)
    # Cambiato dall'app (cambio turno o ferie approvati): ricaricando l'Excel non viene sovrascritto
    nota_modifica = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name_plural = 'turni'
        ordering = ['data', 'dipendente__nome']
        constraints = [models.UniqueConstraint(fields=['dipendente', 'data'], name='un_turno_al_giorno')]

    def __str__(self):
        return f'{self.dipendente} {self.data:%d/%m} {self.descrizione}'

    @property
    def lavora(self):
        return self.fascia in FASCE_LAVORATIVE

    @property
    def descrizione(self):
        if not self.lavora:
            return self.get_fascia_display()
        parti = []
        if self.capoturno:
            parti.append('Capo Turno')
        if self.posto:
            # il posto dice già "Capo Turno" quando lo è
            parti = [self.get_fascia_display()] if self.fascia != Fascia.ALTRO else []
            return ' · '.join(parti + [self.posto])
        if self.fascia != Fascia.ALTRO:
            parti.append(self.get_fascia_display())
        if self.postazione:
            parti.append(self.get_postazione_display())
        return ' · '.join(parti) or self.codice

    @property
    def descrizione_fascia(self):
        """Solo il turno (senza postazione): l'impianto va nel suo riquadro a parte."""
        if not self.lavora:
            return self.get_fascia_display()
        parti = []
        if self.capoturno and 'Capo Turno' not in self.posto:  # il posto del Layout Turni lo dice già
            parti.append('Capo Turno')
        if self.fascia != Fascia.ALTRO:
            parti.append(self.get_fascia_display())
        elif self.capoturno:
            parti.append('turno da indicare')
        return ' · '.join(parti) or self.codice

    # il file a volte scrive solo "CAPO T. - Imp. 1": la fascia la indica poi il Capo Turno o l'ufficio
    SIGLE_CAPO = {Fascia.MATTINA: 'CT · 1T', Fascia.POMERIGGIO: 'CT · 2T', Fascia.NOTTE: 'CT · N', Fascia.GIORNALIERO: 'CT · G'}

    @property
    def capo_da_completare(self):
        return self.capoturno and self.fascia == Fascia.ALTRO

    @property
    def nome_postazione(self):
        if not self.lavora:
            return ''
        return self.posto or (self.get_postazione_display() if self.postazione else '')

    @property
    def orario(self):
        return ORARI.get(self.fascia, '') if self.lavora else ''

    @property
    def orario_pulizie(self):
        return ORARI_PULIZIE.get(self.fascia, '') if self.lavora else ''

    @property
    def inizio(self):
        """Quando comincia il turno (il Capo Turno senza fascia come il 1° turno)."""
        ore = {Fascia.POMERIGGIO: (14, 0), Fascia.NOTTE: (22, 0), Fascia.GIORNALIERO: (8, 0)}.get(self.fascia, (6, 0))
        return timezone.make_aware(datetime.combine(self.data, time(*ore)))

    @property
    def fine(self):
        """Quando finisce il turno (la notte finisce il mattino dopo); il Capo Turno senza fascia come il 1° turno."""
        ore = {Fascia.POMERIGGIO: (22, 0), Fascia.NOTTE: (6, 0), Fascia.GIORNALIERO: (17, 30)}.get(self.fascia, (14, 0))
        giorno = self.data + timedelta(days=1) if self.fascia == Fascia.NOTTE else self.data
        return timezone.make_aware(datetime.combine(giorno, time(*ore)))

    SIGLE = {
        Fascia.MATTINA: '1T',
        Fascia.POMERIGGIO: '2T',
        Fascia.NOTTE: 'N',
        Fascia.GIORNALIERO: 'G',
        # le stesse sigle del foglio «Nomi e sigle» del file turni (Giulia, 23/11/2026)
        Fascia.RIPOSO: 'RIP',
        Fascia.FERIE: 'FER',
        Fascia.FESTA: 'FEST',
        Fascia.PERMESSO: 'PERM',
        Fascia.MALATTIA: 'MAL',
        Fascia.ALTRO: 'CT',
    }

    @property
    def lista_incarichi(self):
        """[(postazione, ruolo), …]; per i turni del vecchio file c'è solo la postazione principale."""
        if self.incarichi:
            return [tuple((i.split('/', 1) + [''])[:2]) for i in self.incarichi.split()]
        return [(self.postazione, self.ruolo)]

    @property
    def posti(self):
        """Il posto dal Layout Turni diviso in (area, ruolo): il primo è quello principale."""
        return [tuple((p.split(' · ', 1) + [''])[:2]) for p in self.posto.split(' + ')] if self.posto else []

    @property
    def sigla(self):
        """Sigla corta per la casella del calendario. Capo Turno: CT | 1T, CT | 2T, CT | N (Giulia, 10/11)."""
        if self.capoturno and self.lavora:
            return self.SIGLE_CAPO.get(self.fascia, 'CT?')
        return self.SIGLE.get(self.fascia, '?')

    SIGLE_POSTAZIONE = {
        Postazione.METALLI: 'MET.',
        Postazione.SABBIA: 'GRAN.',
        Postazione.PIAZZALE: 'PIAZ.',
        Postazione.AUTISTA: 'AUT.',
        Postazione.MANUT: 'OFF.',
        Postazione.UFFICIO: 'UFF.',
        Postazione.IMP1: 'IMP 1',
        Postazione.IMP2: 'IMP 2 INC',  # come «Imp 2 - Inc» del file turni (Giulia, 24/11/2026)
        Postazione.ANALISI: 'ANAL.',
        Postazione.SUPERBI: 'SABB.',
        Postazione.MULINO: 'MUL.',
        Postazione.BARROTTI: 'IMP 2 SCAR',  # come «Imp 2 - Scar»
        Postazione.PALISTA: 'PALA',
        Postazione.ROTOVAGLIO: 'ROT.',
        Postazione.MAGAZZINO: 'MAG.',
    }

    @property
    def sigla_postazione(self):
        """Seconda casellina del calendario: dove si lavora, abbreviato per stare nella cella."""
        return self.SIGLE_POSTAZIONE.get(self.postazione, '') if self.lavora else ''

    @property
    def sigla_fascia(self):
        """Solo il turno (1T, 2T, N, G, R, F…), senza CT: il Capo Turno ha un quadratino suo accanto."""
        return '' if self.fascia == Fascia.ALTRO else self.SIGLE.get(self.fascia, '?')

    @property
    def classe_solo_fascia(self):
        return Turno(fascia=Fascia.MATTINA if self.fascia == Fascia.ALTRO else self.fascia).classe_fascia

    @property
    def classe_fascia(self):
        """Colore della casella del calendario: dipende solo dalla fascia, per leggerlo a colpo d'occhio."""
        if self.capoturno and self.lavora:
            return 'f-capo'
        return {
            Fascia.MATTINA: 'f-mattina',
            Fascia.POMERIGGIO: 'f-pomeriggio',
            Fascia.NOTTE: 'f-notte',
            Fascia.GIORNALIERO: 'f-giorno',
            Fascia.ALTRO: 'f-capo',
            Fascia.FERIE: 'f-ferie',
            Fascia.PERMESSO: 'f-ferie',
            Fascia.MALATTIA: 'f-ferie',
        }.get(self.fascia, 'f-riposo')

    @property
    def colore(self):
        """Classe CSS che richiama i colori dell'Excel."""
        if not self.lavora:
            return 'off'
        if self.fascia == Fascia.NOTTE:
            return 'notte'
        if self.postazione == Postazione.IMP1:
            return 'imp1'
        if self.postazione == Postazione.IMP2:
            return 'imp2'
        return 'altro'


# ---------------------------------------------------------------- Pulizie


class ElementoPulizia(models.Model):
    class Tipo(models.TextChoices):
        MEZZO = 'MEZZO', 'Mezzo'
        ZONA = 'ZONA', "Zona dell'impianto"

    nome = models.CharField(max_length=100, unique=True)
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    istruzioni = models.TextField(blank=True, help_text="Cosa pulire e come: lo vede l'operaio nella checklist")
    attivo = models.BooleanField(default=True)
    luogo = models.CharField(max_length=10, blank=True, help_text='Impianto 1, piazzale, mezzi… (come in Manutenzione)')

    class Modo(models.TextChoices):
        PULIZIA = 'PULIZIA', 'Pulizia (foto facoltative)'
        PULIZIA_FOTO = 'PULIZIA_FOTO', 'Pulizia con foto prima e dopo'
        CONTROLLO = 'CONTROLLO', 'Controllo: solo conferma'
        CONTROLLO_FOTO = 'CONTROLLO_FOTO', 'Controllo con foto'
        SOLO_TASTO = 'SOLO_TASTO', 'Pulizia: solo tasto'
        FOTO_DOPO = 'FOTO_DOPO', 'Pulizia con foto dopo'

    class Convalida(models.TextChoices):
        CT = 'CT', 'Capo Turno'
        PIAZZALE = 'PIAZZALE', 'Responsabile piazzale'
        CT_RP = 'CT_RP', 'Capo Turno, poi responsabile piazzale'
        NESSUNA = 'NESSUNA', 'Nessuna (va subito in archivio)'

    modo = models.CharField(max_length=15, choices=Modo.choices, default=Modo.PULIZIA)
    convalida = models.CharField('chi la convalida', max_length=10, choices=Convalida.choices, default=Convalida.CT)
    tasto = models.CharField('scritta del tasto', max_length=40, blank=True, help_text='es. «Piazzale pulito»; vuoto = «Segnala completata»')
    minuti_prima_fine = models.PositiveSmallIntegerField(
        'si fa da … minuti prima della fine del turno', null=True, blank=True, help_text='vuoto = in qualsiasi momento')
    # quanto dura, dalla colonna «Durata (min)» del file «Regole Pulizie - unico.xlsx» (Giulia, 24/11/2026)
    durata = models.PositiveSmallIntegerField('durata prevista (min)', null=True, blank=True)
    ordine = models.PositiveSmallIntegerField(default=50, help_text='più basso = più in alto nella lista')
    # es. il fermo per il controllo dei vagli zig-zag: in Oggi compare un promemoria con l'ora
    promemoria = models.BooleanField('ricordalo in Oggi', default=False)
    # se al controllo c'è un problema, diventa una segnalazione di guasto di questa macchina (con la foto)
    macchina = models.ForeignKey('Macchina', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    # avvisi automatici sul telefono (Giulia, 12/11/2026): ottiche a metà turno, pozzetti entro le 7,
    # vagli 45 minuti prima della fine, Incolore 1:15 prima della fine, carrelli alle 16
    class Avviso(models.TextChoices):
        NESSUNO = '', 'Nessun avviso'
        META = 'META', 'A metà turno'
        PRIMA = 'PRIMA', 'Minuti prima della fine del turno'
        ORA = 'ORA', "A un'ora precisa"
        ENTRO = 'ENTRO', "Se non è fatta entro un'ora precisa (chiede al Capo Turno)"
        # file «Regole Pulizie - unico.xlsx» (Giulia, 21/11/2026): minuti dopo l'inizio o dopo metà turno
        DOPO_INIZIO = 'INIZIO', "Minuti dopo l'inizio del turno"
        DOPO_META = 'DMETA', 'Minuti dopo metà turno'

    class AvvisoA(models.TextChoices):
        CT_MAN = 'CT_MAN', 'Capo Turno e manutentore'
        CT = 'CT', 'Capo Turno'
        ADDETTI = 'ADDETTI', 'Chi deve fare la pulizia'
        MAN = 'MAN', 'Manutentori'

    avviso = models.CharField('avviso automatico', max_length=6, choices=Avviso.choices, blank=True, default='')
    avviso_minuti = models.PositiveSmallIntegerField('minuti', null=True, blank=True)
    avviso_ora = models.TimeField("all'ora", null=True, blank=True)
    avviso_a = models.CharField('a chi', max_length=8, choices=AvvisoA.choices, blank=True, default='')
    # macchine ottiche: «Pulizia iniziata», poi «Pulizia conclusa» (senza check del manutentore dal 21/11/2026)
    con_avvio = models.BooleanField('tasti Iniziata / Conclusa', default=False)
    # «Orario: Metà turno»: la conferma si accetta da metà turno in poi
    da_meta = models.BooleanField('si fa da metà turno', default=False)

    class Meta:
        verbose_name = 'mezzo / zona da pulire'
        verbose_name_plural = 'mezzi e zone da pulire'
        ordering = ['ordine', 'tipo', 'nome']

    @property
    def controllo(self):
        return self.modo in (self.Modo.CONTROLLO, self.Modo.CONTROLLO_FOTO)

    @property
    def icona(self):
        return '🔍' if self.controllo else '🚜' if self.tipo == self.Tipo.MEZZO else '🧹'

    def __str__(self):
        return self.nome


class RegolaPulizia(models.Model):
    """Chi deve pulire cosa: si applica ai turni che corrispondono a tutti i campi compilati."""

    elemento = models.ForeignKey(ElementoPulizia, on_delete=models.CASCADE, related_name='regole')
    postazione = models.CharField(max_length=10, choices=Postazione.choices, blank=True, help_text='vuoto = tutte')
    fascia = models.CharField(
        max_length=10,
        choices=[(f.value, f.label) for f in Fascia if f in FASCE_LAVORATIVE],
        blank=True,
        help_text='vuoto = tutte',
    )
    solo_capoturno = models.BooleanField(default=False)
    GIORNI = [(0, 'Lunedì'), (1, 'Martedì'), (2, 'Mercoledì'), (3, 'Giovedì'), (4, 'Venerdì'), (5, 'Sabato'), (6, 'Domenica')]
    giorno = models.PositiveSmallIntegerField('solo il', choices=GIORNI, null=True, blank=True, help_text='vuoto = tutti i giorni')
    # sigla del ruolo nel Layout Turni (CT, OdL, Pal, Man…)
    ruolo = models.CharField('solo il ruolo', max_length=10, blank=True, help_text='sigla del Layout Turni (CT, OdL, Pal, Man…); vuoto = tutti')
    # es. i pozzetti: una sola persona al giorno, a turno tra quelli che corrispondono alla regola
    a_rotazione = models.BooleanField('a turno tra gli addetti', default=False)

    class Scelta(models.TextChoices):
        TUTTI = '', 'Tutti quelli che corrispondono'
        MO = 'MO', 'Due competenti macchine ottiche (prima chi ha 1, poi chi ha 2, a caso)'
        NO_MO = 'NO_MO', 'Gli altri, che non fanno le macchine ottiche'

    # macchine ottiche e pavimentazione (Giulia, 11/11/2026)
    scelta = models.CharField('chi tra loro', max_length=6, choices=Scelta.choices, blank=True, default='')
    # pulizie settimanali (Pala, Area Metalli, carrelli): solo l'ultimo turno della settimana previsto
    ultimo_settimana = models.BooleanField("solo l'ultimo turno della settimana", default=False)

    class Meta:
        verbose_name = 'regola pulizia'
        verbose_name_plural = 'regole pulizie'

    def __str__(self):
        chi = ' '.join(
            filter(
                None,
                [
                    'Capo Turno' if self.solo_capoturno else '',
                    self.ruolo,
                    self.get_fascia_display() if self.fascia else '',
                    self.get_postazione_display() if self.postazione else 'tutte le postazioni',
                    self.get_giorno_display().lower() if self.giorno is not None else '',
                    'a turno' if self.a_rotazione else '',
                ],
            )
        )
        return f'{chi} → {self.elemento}'

    def corrisponde(self, turno):
        return (
            not esente_pulizie(turno.dipendente)
            and (not self.fascia or self.fascia == turno.fascia)
            and (not self.solo_capoturno or turno.capoturno)
            and (self.giorno is None or self.giorno == turno.data.weekday())
            # basta uno degli incarichi del turno (es. Capo Turno e palista: le pulizie di tutti e due)
            and any((not self.postazione or self.postazione == p) and (not self.ruolo or self.ruolo.upper() == r.upper())
                    for p, r in turno.lista_incarichi)
        )

    def candidati(self, turno):
        """Chi corrisponde alla regola nello stesso giorno e turno; i Capi Turno non fanno pulizie, supervisionano."""
        return [t for t in Turno.objects.filter(data=turno.data, fascia=turno.fascia, dipendente__attivo=True)
                .select_related('dipendente').order_by('dipendente__nome', 'pk') if self.corrisponde(t) and not t.capoturno]

    def scelti_mo(self, turno, quanti=2):
        """Le due persone delle macchine ottiche: prima chi ha 1 in MO, poi chi ha 2, a caso (ma sempre le stesse
        per quel giorno e turno). Se nessuno ha ancora la competenza caricata, si sceglie tra tutti."""
        import random

        candidati = self.candidati(turno)
        caricati = Dipendente.objects.filter(livello_mo__isnull=False).exists()
        caso = random.Random(f'{turno.data.isoformat()}-{turno.fascia}-{self.postazione}')
        caso.shuffle(candidati)
        if caricati:
            candidati = [t for t in candidati if t.dipendente.livello_mo in (1, 2)]
            candidati.sort(key=lambda t: t.dipendente.livello_mo)
        return {t.pk for t in candidati[:quanti]}

    def si_applica(self, turno):
        if not self.corrisponde(turno):
            return False
        if self.scelta == self.Scelta.MO:
            return turno.pk in self.scelti_mo(turno)
        if self.scelta == self.Scelta.NO_MO:
            # gli altri: chi non è tra i due delle macchine ottiche dello stesso turno e reparto
            regola_mo = RegolaPulizia.objects.filter(scelta=self.Scelta.MO, postazione=self.postazione, ruolo=self.ruolo, fascia=self.fascia,
                                                     elemento__attivo=True).first()
            regola_mo = regola_mo or RegolaPulizia(postazione=self.postazione, ruolo=self.ruolo, fascia=self.fascia, scelta=self.Scelta.MO)
            return turno.pk not in regola_mo.scelti_mo(turno) and not turno.capoturno
        if self.ultimo_settimana:
            ultimi = ultimi_della_settimana(self.elemento, turno)
            if turno.pk not in ultimi:
                return False
            if not self.a_rotazione:
                return True
            # tra chi fa l'ultimo turno, una persona sola (es. un solo manutentore per i carrelli)
            return ultimi[turno.data.toordinal() % len(ultimi)] == turno.pk
        if not self.a_rotazione:
            return True
        # una persona al giorno: si gira tra chi corrisponde, in ordine di nome
        candidati = [t for t in Turno.objects.filter(data=turno.data, fascia=turno.fascia).order_by('dipendente__nome', 'pk')
                     if self.corrisponde(t)]
        return bool(candidati) and candidati[turno.data.toordinal() % len(candidati)].pk == turno.pk


# Persone a cui non si assegnano mai pulizie (Giulia, 01/12/2026): X e Y di Sabbia, che nel file turni si chiamano così.
# Se nel turno c'è anche un'altra persona, la pulizia va a lei; se ci sono solo loro, la pulizia non si crea.
ESENTI_PULIZIE = {'X', 'Y'}


def esente_pulizie(dipendente):
    return (dipendente.nome or '').strip().upper() in ESENTI_PULIZIE


def ultimi_della_settimana(elemento, turno):
    """I turni (pk, in ordine di nome) che fanno l'ultimo turno della settimana per la voce: tra tutti quelli della
    settimana (lunedì-domenica) che corrispondono a una delle sue regole «ultimo turno», quelli che finiscono per ultimi."""
    lunedi = turno.data - timedelta(days=turno.data.weekday())
    regole = [r for r in elemento.regole.all() if r.ultimo_settimana]
    turni = [t for t in Turno.objects.filter(data__range=(lunedi, lunedi + timedelta(days=6)), dipendente__attivo=True,
                                             capoturno=False).select_related('dipendente').order_by('dipendente__nome', 'pk')
             if t.lavora and any(r.corrisponde(t) for r in regole)]
    if not turni:
        return []
    ultima = max(t.fine for t in turni)
    return [t.pk for t in turni if t.fine == ultima]


def percorso_foto(istanza, nome):
    return f'pulizie/{istanza.turno.data:%Y/%m}/{istanza.turno_id}-{istanza.elemento_id}-{timezone.now():%H%M%S}.jpg'


def percorso_foto_richiesta(istanza, nome):
    return f'pulizie/{istanza.turno.data:%Y/%m}/{istanza.turno_id}-richiesta-{timezone.now():%H%M%S}.jpg'


def percorso_foto_prima(istanza, nome):
    return f'pulizie/{istanza.turno.data:%Y/%m}/{istanza.turno_id}-{istanza.elemento_id}-prima-{timezone.now():%H%M%S}.jpg'


# durate di «Richiedi pulizia» (Giulia, 01/12/2026): fino al turno intero, che è la pulizia straordinaria
DURATE_PULIZIA = [(15, '15 min'), (30, '30 min'), (45, '45 min'), (60, '1 ora'), (120, '2 ore'), (0, 'Turno intero')]


class Pulizia(models.Model):
    class Stato(models.TextChoices):
        DA_FARE = 'DA_FARE', 'Da fare'
        FATTA = 'FATTA', 'Fatta'
        VERIFICATA = 'VERIFICATA', 'Verificata'
        SEGNALATA = 'SEGNALATA', 'Da rifare'
        IMPEDITA = 'IMPEDITA', 'Non eseguibile'
        # a fine turno, se nessuno l'ha fatta né segnalata (Giulia, 21/11/2026)
        NON_ESEGUITA = 'NON_ESEGUITA', 'Non eseguita'
        # i tre tasti del responsabile piazzale (Giulia, 03/12/2026): Convalida / Convalida parzialmente / Non idonea;
        # tutti e tre chiudono la pulizia, gli ultimi due lasciano una riga tra le inadempienze dell'operatore
        PARZIALE = 'PARZIALE', 'Convalidata in parte'
        NON_IDONEA = 'NON_IDONEA', 'Non idonea'

    # chiuse dal controllo (Capo Turno o responsabile piazzale): contano come fatte
    CHIUSE = (Stato.VERIFICATA, Stato.PARZIALE, Stato.NON_IDONEA)

    MOTIVI_IMPEDIMENTO = ['Mezzo in uso', 'Zona non accessibile', 'Mancano i prodotti', 'Guasto', 'Tempo insufficiente', 'Altro']

    turno = models.ForeignKey(Turno, on_delete=models.CASCADE, related_name='pulizie')
    # vuoto per le pulizie scritte solo nel commento ("Aggiungi pulizia" / "Richiedi pulizia" della nuova app)
    elemento = models.ForeignKey(ElementoPulizia, on_delete=models.PROTECT, null=True, blank=True)
    aggiunta_da_operaio = models.BooleanField(default=False, help_text='mezzo usato aggiunto a mano')
    # "Richiedi pulizia": un collega (di solito il Capo Turno) la chiede a chi è in turno
    richiesta_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    stato = models.CharField(max_length=12, choices=Stato.choices, default=Stato.DA_FARE)
    fatta_il = models.DateTimeField(null=True, blank=True)
    foto_prima = models.ImageField('foto prima', upload_to=percorso_foto_prima, blank=True)
    # "Richiedi pulizia": la foto di cosa va pulito, scattata da chi la chiede
    foto_richiesta = models.ImageField('foto della richiesta', upload_to=percorso_foto_richiesta, blank=True)
    foto = models.ImageField('foto dopo', upload_to=percorso_foto, blank=True)
    nota = models.CharField(max_length=300, blank=True)
    verificata_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    verificata_il = models.DateTimeField(null=True, blank=True)
    nota_verifica = models.CharField(max_length=300, blank=True)
    # convalida in due passaggi (voci "Capo Turno, poi responsabile piazzale"): l'ok del Capo Turno
    ok_capoturno_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    ok_capoturno_il = models.DateTimeField(null=True, blank=True)
    # «Pulizia iniziata» e spunta «Manutentore: completato» (macchine ottiche, Giulia 12/11/2026)
    iniziata_il = models.DateTimeField(null=True, blank=True)
    ok_manutentore_da = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    ok_manutentore_il = models.DateTimeField(null=True, blank=True)
    # a volte la fa un collega libero in quel momento: il Capo Turno cambia il nome (es. pozzetti)
    fatta_da = models.ForeignKey('Dipendente', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    # «Richiedi pulizia» unico (Giulia, 01/12/2026): minuti; 0 = turno intero, cioè pulizia straordinaria
    durata = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        verbose_name_plural = 'pulizie'
        ordering = ['elemento__ordine', 'elemento__tipo', 'elemento__nome']
        constraints = [models.UniqueConstraint(fields=['turno', 'elemento'], condition=models.Q(elemento__isnull=False),
                                               name='una_pulizia_per_elemento')]

    def __str__(self):
        return f'{self.turno} — {self.titolo} ({self.get_stato_display()})'

    @property
    def da_quando(self):
        """Da che ora si può fare (es. Linea incolore: un'ora prima della fine del turno); None = subito."""
        if self.elemento_id and self.elemento.da_meta:
            return self.turno.inizio + (self.turno.fine - self.turno.inizio) / 2
        if self.elemento_id and self.elemento.minuti_prima_fine:
            return self.turno.fine - timedelta(minutes=self.elemento.minuti_prima_fine)
        return None

    @property
    def disponibile(self):
        return self.da_quando is None or timezone.now() >= self.da_quando

    @property
    def icona(self):
        return self.elemento.icona if self.elemento_id else '🧹'

    @property
    def straordinaria(self):
        return self.durata == 0

    @property
    def durata_testo(self):
        return dict(DURATE_PULIZIA).get(self.durata, '') if self.durata is not None else ''

    @property
    def titolo(self):
        """Il mezzo o la zona; per le pulizie scritte a mano, l'inizio del commento."""
        if self.elemento_id:
            return self.elemento.nome
        testo = (self.nota or '').strip()
        return (testo[:40] + '…') if len(testo) > 40 else (testo or 'Pulizia')


def percorso_allegato(istanza, nome):
    import os

    est = (os.path.splitext(nome)[1] or '.jpg').lower()[:6]
    t = istanza.pulizia.turno
    return f'pulizie/{t.data:%Y/%m}/{t.pk}-{istanza.pulizia_id}-{istanza.momento.lower()}-{timezone.now():%H%M%S%f}{est}'


class AllegatoPulizia(models.Model):
    """Le foto e i video in più di una pulizia o di un controllo (Giulia, 21/11/2026: più foto, più video e le note).
    La prima foto «prima» e la prima «dopo» restano anche nei campi della pulizia, come prima."""

    class Momento(models.TextChoices):
        PRIMA = 'PRIMA', 'Prima'
        DOPO = 'DOPO', 'Dopo'
        MOTIVO = 'MOTIVO', 'Motivo (non si può fare / problema)'

    pulizia = models.ForeignKey(Pulizia, on_delete=models.CASCADE, related_name='allegati')
    momento = models.CharField(max_length=6, choices=Momento.choices, default=Momento.DOPO)
    file = models.FileField(upload_to=percorso_allegato)
    video = models.BooleanField(default=False)
    tipo_file = models.CharField(max_length=60, blank=True)
    creato_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'foto o video della pulizia'
        verbose_name_plural = 'foto e video delle pulizie'
        ordering = ['momento', 'pk']


def percorso_anticipo(istanza, nome):
    import os

    est = (os.path.splitext(nome)[1] or '.jpg').lower()[:6]
    return f'pulizie/anticipo/{timezone.now():%Y/%m}/{istanza.pulizia_id}-{istanza.campo}-{timezone.now():%H%M%S%f}{est}'


class Inadempienza(models.Model):
    """Il registro delle inadempienze di ogni dipendente (Giulia, 03/12/2026): l'ufficio le consulta per valutare
    provvedimenti. Non solo pulizie (Giulia, 04/12/2026): presenze, comunicazioni, manutenzione, produzione, analisi
    e qualsiasi altro motivo. Le pulizie arrivano da sole dall'app; le altre le registra l'ufficio dalla pagina
    Personale del PC (proposta A scelta da Giulia il 04/12/2026)."""

    class Categoria(models.TextChoices):
        PRESENZE = 'PRESENZE', 'Presenze'
        COMUNICAZIONI = 'COMUNICAZIONI', 'Comunicazioni'
        PULIZIE = 'PULIZIE', 'Pulizie'
        MANUTENZIONE = 'MANUTENZIONE', 'Manutenzione'
        PRODUZIONE = 'PRODUZIONE', 'Produzione'
        ANALISI = 'ANALISI', 'Analisi'
        ALTRO = 'ALTRO', 'Altro'

    class Tipo(models.TextChoices):
        RITARDO = 'RITARDO', 'Ingresso in ritardo'
        USCITA_ANTICIPATA = 'USCITA_ANT', 'Uscita anticipata'
        ASSENZA = 'ASSENZA', 'Assenza non giustificata'
        MANCATA_COMUNICAZIONE = 'MANCATA_COM', 'Mancata comunicazione'
        PULIZIA_PARZIALE = 'PUL_PARZIALE', 'Pulizia convalidata in parte'
        PULIZIA_NON_IDONEA = 'PUL_NON_IDONEA', 'Pulizia non idonea'
        PULIZIA_NON_ESEGUITA = 'PUL_NON_ESEGUITA', 'Pulizia non eseguita'
        GUASTO_NON_SEGNALATO = 'GUASTO_NON_SEGN', 'Guasto non segnalato'
        CONTROLLO_SALTATO = 'CONTROLLO_SALTATO', 'Controllo non eseguito'
        FERMO_NON_REGISTRATO = 'FERMO_NON_REG', 'Fermo non registrato'
        ERRORE_PRODUZIONE = 'ERRORE_PROD', 'Errore di produzione'
        ANALISI_NON_ESEGUITA = 'ANALISI_NON_ES', 'Analisi o campione non eseguito'
        ALTRO = 'ALTRO', 'Altro'

    # i tipi di ogni categoria; «Altro» va bene in tutte (si spiega nella nota)
    TIPI_DI = {
        Categoria.PRESENZE: [Tipo.RITARDO, Tipo.USCITA_ANTICIPATA, Tipo.ASSENZA],
        Categoria.COMUNICAZIONI: [Tipo.MANCATA_COMUNICAZIONE],
        Categoria.PULIZIE: [Tipo.PULIZIA_PARZIALE, Tipo.PULIZIA_NON_IDONEA, Tipo.PULIZIA_NON_ESEGUITA],
        Categoria.MANUTENZIONE: [Tipo.GUASTO_NON_SEGNALATO, Tipo.CONTROLLO_SALTATO],
        Categoria.PRODUZIONE: [Tipo.FERMO_NON_REGISTRATO, Tipo.ERRORE_PRODUZIONE],
        Categoria.ANALISI: [Tipo.ANALISI_NON_ESEGUITA],
        Categoria.ALTRO: [],
    }

    dipendente = models.ForeignKey('Dipendente', on_delete=models.CASCADE, related_name='inadempienze')
    data = models.DateField()
    categoria = models.CharField(max_length=15, choices=Categoria.choices, default=Categoria.ALTRO, db_index=True)
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    pulizia = models.ForeignKey(Pulizia, null=True, blank=True, on_delete=models.SET_NULL, related_name='inadempienze')
    segnalata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    nota = models.CharField(max_length=300, blank=True)
    creata_il = models.DateTimeField(auto_now_add=True)
    # cosa ha deciso l'ufficio (richiamo verbale, scritto…)
    provvedimento = models.CharField(max_length=120, blank=True)
    provvedimento_il = models.DateField(null=True, blank=True)
    provvedimento_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        verbose_name_plural = 'inadempienze'
        ordering = ['-data', '-pk']
        constraints = [models.UniqueConstraint(fields=['pulizia', 'tipo'], condition=models.Q(pulizia__isnull=False),
                                               name='una_inadempienza_per_pulizia')]

    def __str__(self):
        return f'{self.dipendente} · {self.get_tipo_display()} · {self.data:%d/%m/%Y}'

    @classmethod
    def categoria_di(cls, tipo):
        return next((c for c, tipi in cls.TIPI_DI.items() if tipo in tipi), cls.Categoria.ALTRO)

    def save(self, *args, **kwargs):
        # la categoria segue il tipo; con «Altro» resta quella scelta dall'ufficio
        if self.tipo != self.Tipo.ALTRO:
            self.categoria = self.categoria_di(self.tipo)
        super().save(*args, **kwargs)


class FotoSegnalata(models.Model):
    """«Convalida parzialmente»: le foto dell'operatore che il responsabile piazzale ha segnato, con cosa non va.
    quale = 'prima' | 'dopo' (le foto di sempre) oppure l'allegato."""

    inadempienza = models.ForeignKey(Inadempienza, on_delete=models.CASCADE, related_name='foto_segnate')
    quale = models.CharField(max_length=6, blank=True)
    allegato = models.ForeignKey(AllegatoPulizia, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    nota = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = 'foto segnata'
        verbose_name_plural = 'foto segnate'
        ordering = ['pk']


class FotoAnticipata(models.Model):
    """Foto e video mandati appena scelti, prima di toccare «Conferma pulizia» (Giulia, 01/12/2026: con la rete
    dell'impianto l'invio di tutte le foto insieme durava minuti). Alla conferma diventano le foto della pulizia;
    quelle mai usate si cancellano dopo 2 giorni."""

    pulizia = models.ForeignKey(Pulizia, on_delete=models.CASCADE, related_name='foto_anticipate')
    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    campo = models.CharField(max_length=10)  # foto_prima / foto
    file = models.FileField(upload_to=percorso_anticipo)
    tipo_file = models.CharField(max_length=60, blank=True)
    creata_il = models.DateTimeField(auto_now_add=True)


class PuliziaGenerale(models.Model):
    """Ogni 2 settimane il responsabile piazzale decide se la pulizia generale dell'Impianto 2 è da fare."""

    OGNI_GIORNI = 14

    class Esito(models.TextChoices):
        DA_FARE = 'DA_FARE', 'Da fare'
        NON_NECESSARIA = 'NON_NECESSARIA', 'Non necessaria'

    data = models.DateField()
    esito = models.CharField(max_length=15, choices=Esito.choices, blank=True)
    deciso_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    deciso_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'pulizia generale Impianto 2'
        verbose_name_plural = 'pulizie generali Impianto 2'
        ordering = ['-data']

    def __str__(self):
        return f'{self.data:%d/%m/%Y} · {self.get_esito_display() or "da decidere"}'


# ---------------------------------------------------------------- Richieste


class CambioTurno(models.Model):
    """Due colleghi si scambiano il turno in uno o due giorni.

    Esempio "lavoro contro riposo": il giorno 1 lavora il richiedente e riposa il collega,
    il giorno 2 il contrario; dopo il cambio è tutto invertito. Con un giorno solo si
    scambiano due turni dello stesso giorno (es. 1° turno con 2° turno).
    Lo accetta prima il collega, poi lo approva il responsabile turni.
    """

    class Stato(models.TextChoices):
        ATTESA_COLLEGA = 'ATTESA_COLLEGA', 'In attesa del collega'
        ATTESA_UFFICIO = 'ATTESA_UFFICIO', "In attesa dell'ufficio"
        APPROVATO = 'APPROVATO', 'Approvato'
        RIFIUTATO_COLLEGA = 'RIFIUTATO_COLLEGA', 'Rifiutato dal collega'
        RIFIUTATO_UFFICIO = 'RIFIUTATO_UFFICIO', "Rifiutato dall'ufficio"
        ANNULLATO = 'ANNULLATO', 'Annullato'

    IN_CORSO = (Stato.ATTESA_COLLEGA, Stato.ATTESA_UFFICIO)

    richiedente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='cambi_chiesti')
    collega = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='cambi_ricevuti')
    giorno1 = models.DateField('giorno')
    giorno2 = models.DateField('giorno di recupero', null=True, blank=True)
    # I turni com'erano al momento della richiesta: se nel frattempo cambiano, il cambio non si applica
    situazione = models.JSONField(default=dict, editable=False)
    motivo = models.CharField(max_length=300, blank=True)
    stato = models.CharField(max_length=20, choices=Stato.choices, default=Stato.ATTESA_COLLEGA)
    creato_il = models.DateTimeField(auto_now_add=True)
    risposta_collega_il = models.DateTimeField(null=True, blank=True)
    gestito_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    gestito_il = models.DateTimeField(null=True, blank=True)
    nota_ufficio = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = 'cambio turno'
        verbose_name_plural = 'cambi turno'
        ordering = ['-creato_il']
        permissions = [('approva_richieste', 'Può approvare cambi turno e ferie')]

    def __str__(self):
        return f'{self.richiedente} ↔ {self.collega} {self.giorno1:%d/%m}'

    @property
    def giorni(self):
        return [g for g in (self.giorno1, self.giorno2) if g]

    @property
    def in_corso(self):
        return self.stato in self.IN_CORSO

    @property
    def scaduto(self):
        return self.in_corso and self.giorno1 <= timezone.localdate()


class ModificaTurno(models.Model):
    """L'ufficio ricarica i turni di questa settimana o della prossima e il turno di qualcuno cambia:
    la persona deve premere "Presa visione"; l'ufficio vede chi l'ha già fatto."""

    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='modifiche_turno')
    data = models.DateField()
    prima = models.CharField(max_length=80)
    dopo = models.CharField(max_length=80)
    creata_il = models.DateTimeField(auto_now_add=True)
    vista_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'modifica turno'
        verbose_name_plural = 'modifiche turno'
        ordering = ['data', 'creata_il']

    def __str__(self):
        return f'{self.dipendente} {self.data:%d/%m}: {self.prima} → {self.dopo}'


class RichiestaFerie(models.Model):
    class Tipo(models.TextChoices):
        FERIE = 'FERIE', 'Ferie'
        PERMESSO = 'PERMESSO', 'Permesso'

    class Stato(models.TextChoices):
        ATTESA = 'ATTESA', "In attesa dell'ufficio"
        APPROVATA = 'APPROVATA', 'Approvata'
        RIFIUTATA = 'RIFIUTATA', 'Rifiutata'
        ANNULLATA = 'ANNULLATA', 'Annullata'

    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='richieste_ferie')
    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.FERIE)
    dal = models.DateField()
    al = models.DateField()
    motivo = models.CharField(max_length=300, blank=True)
    # permesso a ore: dalle/alle nello stesso giorno (vuoti = giornate intere)
    dalle = models.TimeField(null=True, blank=True)
    alle = models.TimeField(null=True, blank=True)
    stato = models.CharField(max_length=10, choices=Stato.choices, default=Stato.ATTESA)
    creata_il = models.DateTimeField(auto_now_add=True)
    gestita_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    gestita_il = models.DateTimeField(null=True, blank=True)
    nota_ufficio = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = 'richiesta ferie'
        verbose_name_plural = 'richieste ferie'
        ordering = ['-creata_il']

    def __str__(self):
        return f'{self.dipendente} {self.get_tipo_display()} {self.dal:%d/%m}–{self.al:%d/%m}'

    @property
    def giorni(self):
        return (self.al - self.dal).days + 1

    @property
    def fascia(self):
        return Fascia.FERIE if self.tipo == self.Tipo.FERIE else Fascia.PERMESSO

    @property
    def a_ore(self):
        return bool(self.dalle and self.alle)

    @property
    def orario(self):
        """Es. "esce alle 11:00", "entra alle 9:30", "dalle 8:00 alle 10:00"."""
        f = lambda t: f'{t.hour}:{t.minute:02d}'
        if self.dalle and self.alle:
            return f'dalle {f(self.dalle)} alle {f(self.alle)}'
        if self.dalle:
            return f'esce alle {f(self.dalle)}'
        if self.alle:
            return f'entra alle {f(self.alle)}'
        return ''


class SaldoFerie(models.Model):
    """Ferie e ROL residui di una persona a una data (dal file dell'ufficio o dal cedolino).
    Le richieste approvate dopo quella data si tolgono da sole: vedi saldi.py."""

    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='saldi')
    al = models.DateField('saldo al')
    ferie_ore = models.DecimalField('ferie residue (ore)', max_digits=6, decimal_places=2)
    rol_ore = models.DecimalField('ROL residui (ore)', max_digits=6, decimal_places=2)
    caricato_il = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'saldo ferie e ROL'
        verbose_name_plural = 'saldi ferie e ROL'
        ordering = ['-al', 'dipendente__nome']
        constraints = [models.UniqueConstraint(fields=['dipendente', 'al'], name='un_saldo_per_data')]

    def __str__(self):
        return f'{self.dipendente} al {self.al:%d/%m/%Y}'


class TurnoExtra(models.Model):
    """L'ufficio cerca volontari (es. "domenica serve un 1° turno in più"): gli operai si
    offrono dall'app, l'ufficio sceglie e il turno compare nel calendario dei confermati."""

    data = models.DateField()
    fascia = models.CharField(
        max_length=10, choices=[(f.value, f.label) for f in Fascia if f in FASCE_LAVORATIVE and f != Fascia.ALTRO]
    )
    postazione = models.CharField(max_length=10, choices=Postazione.choices, blank=True)
    # chi può offrirsi: vuoto = chiunque
    ruolo = models.CharField(
        'chi serve', max_length=12, blank=True,
        # «Capo Turno» si può cercare come gli altri ruoli (Giulia, 25/11/2026)
        choices=[('CT', 'Capo Turno'), (Mansione.OPERAIO, 'Operatore di Linea')]
        + [c for c in Mansione.choices if c[0] not in (Mansione.UFFICIO, Mansione.OPERAIO)],
    )
    posti = models.PositiveSmallIntegerField(default=1)
    nota = models.CharField(max_length=300, blank=True)
    chiusa = models.BooleanField(default=False)
    creata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    creata_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'turno extra'
        verbose_name_plural = 'turni extra'
        ordering = ['data', 'creata_il']

    def __str__(self):
        return f'{self.data:%d/%m} {self.descrizione}'

    @property
    def descrizione(self):
        parti = [self.get_fascia_display()]
        if self.postazione:
            parti.append(self.get_postazione_display())
        return ' · '.join(parti)

    @property
    def sigla(self):
        return Turno.SIGLE.get(self.fascia, '?')

    @property
    def descrizione_fascia(self):
        return self.get_fascia_display()

    @property
    def nome_postazione(self):
        return self.get_postazione_display() if self.postazione else ''

    @property
    def orario(self):
        return ORARI.get(self.fascia, '')

    @property
    def classe_fascia(self):
        return Turno(fascia=self.fascia).classe_fascia

    @property
    def confermati(self):
        return [d for d in self.disponibilita.all() if d.confermata]

    @property
    def mancano(self):
        return max(0, self.posti - len(self.confermati))


class Disponibilita(models.Model):
    extra = models.ForeignKey(TurnoExtra, on_delete=models.CASCADE, related_name='disponibilita')
    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='disponibilita')
    confermata = models.BooleanField(default=False)
    creata_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = 'disponibilità'
        ordering = ['creata_il']
        constraints = [models.UniqueConstraint(fields=['extra', 'dipendente'], name='una_disponibilita')]


class AvvisoAssenza(models.Model):
    """Malattia, uscita anticipata, ritardo: lo vedono solo il responsabile turni e il Capo Turno."""

    class Tipo(models.TextChoices):
        MALATTIA = 'MALATTIA', 'Malattia'
        USCITA = 'USCITA', 'Uscita anticipata'
        RITARDO = 'RITARDO', 'Ritardo'
        ALTRO = 'ALTRO', 'Altro'

    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='avvisi')
    data = models.DateField()
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    nota = models.CharField(max_length=300, blank=True)
    # uscita anticipata: "dalle" (ora in cui esce); ritardo: "alle" (ora in cui entra); altro: tutte e due
    dalle = models.TimeField(null=True, blank=True)
    alle = models.TimeField(null=True, blank=True)
    creato_il = models.DateTimeField(auto_now_add=True)
    visto_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    visto_il = models.DateTimeField(null=True, blank=True)
    annullato_il = models.DateTimeField(null=True, blank=True)
    # ritardi e uscite anticipate vanno convalidati dall'ufficio (Giulia, 11/11/2026): 'approvato' / 'rifiutato'
    esito = models.CharField(max_length=10, blank=True)
    nota_ufficio = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = 'avviso di assenza'
        verbose_name_plural = 'avvisi di assenza'
        ordering = ['-creato_il']

    def __str__(self):
        return f'{self.dipendente} {self.data:%d/%m} {self.get_tipo_display()}'

    @property
    def orario(self):
        """Es. "esce alle 11:00", "entra alle 9:30", "dalle 8:00 alle 10:00"."""
        f = lambda t: f'{t.hour}:{t.minute:02d}'
        if self.dalle and self.alle:
            return f'dalle {f(self.dalle)} alle {f(self.alle)}'
        if self.dalle:
            return f'esce alle {f(self.dalle)}'
        if self.alle:
            return f'entra alle {f(self.alle)}'
        return ''


# ---------------------------------------------------------------- Messaggi


class Annuncio(models.Model):
    """Bacheca: scrive solo il responsabile turni, leggono tutti."""

    testo = models.TextField(max_length=2000)
    importante = models.BooleanField(default=False)
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    creato_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = 'annunci'
        ordering = ['-creato_il']


class Chat(models.Model):
    """Una chat di gruppo. "Tutti" = ogni utente attivo; altrimenti solo i membri scelti.
    La direzione è sempre dentro: le chat sono lo storico dell'azienda."""

    nome = models.CharField(max_length=60, unique=True)
    emoji = models.CharField(max_length=8, blank=True)
    tutti = models.BooleanField('aperta a tutti', default=True)
    membri = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='chat')
    ordine = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name_plural = 'chat'
        ordering = ['ordine', 'nome']

    def __str__(self):
        return self.nome


def percorso_documento_chat(istanza, nome):
    import os
    import uuid

    return f'chat/documenti/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{os.path.splitext(nome)[1].lower()}'


def percorso_video_chat(istanza, nome):
    import os
    import uuid

    return f'chat/video/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{os.path.splitext(nome)[1].lower() or ".mp4"}'


class MessaggioChat(models.Model):
    """Messaggio in una chat di gruppo."""

    chat = models.ForeignKey(Chat, null=True, on_delete=models.CASCADE, related_name='messaggi')
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    testo = models.TextField(max_length=1000, blank=True)
    # foto scattata o caricata dal telefono (Giulia, 11/11/2026)
    foto = models.ImageField(upload_to='chat/%Y/%m/', blank=True)
    # documento allegato: PDF, Word, Excel... (Giulia, 12/11/2026)
    documento = models.FileField(upload_to=percorso_documento_chat, blank=True)
    documento_nome = models.CharField(max_length=200, blank=True)
    # video registrato o caricato dal telefono (Giulia, 22/11/2026)
    video = models.FileField(upload_to=percorso_video_chat, blank=True)
    video_tipo = models.CharField(max_length=60, blank=True)
    # risposta a un messaggio, come WhatsApp: si scorre il fumetto verso destra (Giulia, 22/11/2026)
    risposta_a = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='risposte')
    creato_il = models.DateTimeField(auto_now_add=True)
    eliminato = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'messaggio chat'
        verbose_name_plural = 'messaggi chat'
        ordering = ['creato_il']


class ReazioneChat(models.Model):
    """Reazione a un messaggio (👍 ❤️ 😂 …), una per persona: toccarla di nuovo la toglie (Giulia, 22/11/2026)."""

    messaggio = models.ForeignKey(MessaggioChat, on_delete=models.CASCADE, related_name='reazioni')
    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    emoji = models.CharField(max_length=16)
    creato_il = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'reazione chat'
        verbose_name_plural = 'reazioni chat'
        constraints = [models.UniqueConstraint(fields=['messaggio', 'utente'], name='una_reazione_a_testa')]


class FotoUtente(models.Model):
    """Foto profilo di chi non è un dipendente (ufficio): tutti hanno il tondino con la foto (Giulia, 11/11/2026)."""

    utente = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='foto_profilo')
    foto = models.ImageField(upload_to='profili/')

    class Meta:
        verbose_name_plural = 'foto utenti'


class VistaMessaggio(models.Model):
    """Quando una persona ha visto un messaggio (per «Info messaggio» con l'orario, Giulia 12/11/2026)."""

    messaggio = models.ForeignKey(MessaggioChat, on_delete=models.CASCADE, related_name='viste')
    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    il = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['messaggio', 'utente'], name='una_vista_per_messaggio')]


class Sondaggio(models.Model):
    """Un sondaggio in una chat: compare nella chat come messaggio, ognuno vota toccando un'opzione."""

    messaggio = models.OneToOneField(MessaggioChat, on_delete=models.CASCADE, related_name='sondaggio')
    domanda = models.CharField(max_length=200)
    una_risposta = models.BooleanField('una sola risposta per persona', default=True)

    class Meta:
        verbose_name_plural = 'sondaggi'

    def __str__(self):
        return self.domanda


class OpzioneSondaggio(models.Model):
    sondaggio = models.ForeignKey(Sondaggio, on_delete=models.CASCADE, related_name='opzioni')
    testo = models.CharField(max_length=100)
    ordine = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['ordine', 'pk']


class VotoSondaggio(models.Model):
    opzione = models.ForeignKey(OpzioneSondaggio, on_delete=models.CASCADE, related_name='voti')
    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    il = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['opzione', 'utente'], name='un_voto_per_opzione')]


class StatoMessaggi(models.Model):
    """Fin dove ha letto ogni utente (per i pallini dei non letti) e se vuole le notifiche della chat."""

    utente = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='stato_messaggi')
    bacheca_letta_il = models.DateTimeField(null=True, blank=True)
    chat_letta_fino = models.PositiveBigIntegerField(default=0)
    notifiche_chat = models.BooleanField(default=True)
    # notifiche spente solo per alcuni gruppi (tasto Notifiche in Info gruppo, Giulia 12/11/2026)
    chat_silenziate = models.ManyToManyField(Chat, blank=True, related_name='+')


class LetturaChat(models.Model):
    """Fin dove ha letto ogni utente in ciascuna chat (per i non letti)."""

    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='letture_chat')
    chat = models.ForeignKey(Chat, on_delete=models.CASCADE, related_name='letture')
    letta_fino = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['utente', 'chat'], name='una_lettura_per_chat')]


class Notifica(models.Model):
    """Il centro notifiche (il cuore in alto a destra): una riga per ogni avviso mandato a una persona
    (richieste, approvazioni, cambi turno, menzioni in chat…). I semplici messaggi di chat non ci finiscono."""

    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifiche')
    titolo = models.CharField(max_length=120)
    testo = models.CharField(max_length=300, blank=True)
    url = models.CharField(max_length=300, blank=True)
    creata_il = models.DateTimeField(auto_now_add=True)
    letta_il = models.DateTimeField(null=True, blank=True)
    # chi l'ha generata (il tondino a sinistra: la sua foto o le iniziali) e a cosa si riferisce,
    # per i tasti Conferma / Rifiuta come su Instagram (Giulia, 10/11)
    mittente = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Tipo(models.TextChoices):
        AVVISO = '', 'Avviso'
        CAMBIO = 'cambio', 'Cambio turno da confermare (collega)'
        CAMBIO_UFFICIO = 'cambio_ufficio', 'Cambio turno da approvare (ufficio)'
        MANUTENZIONE = 'manutenzione', 'Richiesta di manutenzione'
        PULIZIA = 'pulizia', 'Pulizia richiesta (accettata in automatico)'
        MENZIONE = 'menzione', 'Menzione in chat'
        RIUNIONE = 'riunione', 'Invito a una riunione'
        DOCUMENTO = 'documento', 'Documento da leggere'

    tipo = models.CharField(max_length=20, choices=Tipo.choices, blank=True, default='')
    oggetto_id = models.PositiveIntegerField(null=True, blank=True)
    # la scelta fatta dalla notifica: "confermata" / "rifiutata"
    esito = models.CharField(max_length=12, blank=True)

    class Meta:
        verbose_name_plural = 'notifiche'
        ordering = ['-creata_il']
        indexes = [models.Index(fields=['utente', 'letta_il'])]

    def __str__(self):
        return f'{self.utente} · {self.titolo}'


class Riunione(models.Model):
    """Una riunione programmata dall'ufficio (Giulia, 10/11/2026): gli invitati la ricevono come notifica,
    confermano o no la partecipazione e la vedono come riquadro nella settimana dei turni."""

    titolo = models.CharField(max_length=120)
    luogo = models.CharField(max_length=80, default='Ufficio')
    inizio = models.DateTimeField()
    fine = models.DateTimeField()
    note = models.TextField(blank=True)
    creata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    creata_il = models.DateTimeField(auto_now_add=True)
    annullata = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = 'riunioni'
        ordering = ['inizio']

    def __str__(self):
        return f'{self.titolo} · {self.inizio:%d/%m %H:%M}'


class InvitoRiunione(models.Model):
    class Risposta(models.TextChoices):
        ATTESA = '', 'Da confermare'
        SI = 'si', 'Partecipa'
        NO = 'no', 'Non partecipa'

    riunione = models.ForeignKey(Riunione, on_delete=models.CASCADE, related_name='inviti')
    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='inviti_riunione')
    risposta = models.CharField(max_length=2, choices=Risposta.choices, blank=True, default='')
    risposto_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = 'inviti alle riunioni'
        constraints = [models.UniqueConstraint(fields=['riunione', 'dipendente'], name='un_invito_a_testa')]

    def get_stato_display(self):
        return self.get_risposta_display()

    def __str__(self):
        return f'{self.dipendente} · {self.riunione}'


class Scadenza(models.Model):
    """Scadenze del personale (Giulia, 11/11/2026): visite mediche, corsi sicurezza, patentini, contratti a termine.
    L'ufficio le vede in ordine di scadenza e riceve l'avviso nel centro notifiche quando si avvicinano."""

    class Tipo(models.TextChoices):
        VISITA = 'VISITA', 'Visita medica'
        CORSO = 'CORSO', 'Corso sicurezza'
        PATENTINO = 'PATENTINO', 'Patentino / abilitazione'
        CONTRATTO = 'CONTRATTO', 'Contratto a termine'
        ALTRO = 'ALTRO', 'Altro'

    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='scadenze')
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    descrizione = models.CharField(max_length=120, blank=True, help_text='es. carrello elevatore, formazione specifica')
    scade_il = models.DateField()
    preavviso_giorni = models.PositiveSmallIntegerField(default=30)
    note = models.CharField(max_length=300, blank=True)
    chiusa_il = models.DateTimeField(null=True, blank=True)  # non serve più (es. contratto trasformato)
    creata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    creata_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = 'scadenze'
        ordering = ['scade_il']

    def __str__(self):
        return f'{self.get_tipo_display()} · {self.dipendente} · {self.scade_il:%d/%m/%Y}'

    @property
    def giorni(self):
        return (self.scade_il - timezone.localdate()).days

    @property
    def stato(self):
        """scaduta / vicina (entro il preavviso) / ok"""
        if self.giorni < 0:
            return 'scaduta'
        return 'vicina' if self.giorni <= self.preavviso_giorni else 'ok'


def percorso_documento(istanza, nome):
    import os
    import uuid

    return f'documenti/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{os.path.splitext(nome)[1].lower()}'


class Documento(models.Model):
    """Documenti per i dipendenti (Giulia, 11/11/2026): buste paga (a una persona), regolamenti e comunicazioni
    (a tutti). Se serve, il dipendente conferma la presa visione."""

    class Tipo(models.TextChoices):
        BUSTA = 'BUSTA', 'Busta paga'
        REGOLAMENTO = 'REGOLAMENTO', 'Regolamento'
        COMUNICAZIONE = 'COMUNICAZIONE', 'Comunicazione ufficiale'
        ALTRO = 'ALTRO', 'Altro'

    titolo = models.CharField(max_length=120)
    tipo = models.CharField(max_length=14, choices=Tipo.choices)
    file = models.FileField(upload_to=percorso_documento)
    nome_file = models.CharField(max_length=150, blank=True)
    dipendente = models.ForeignKey(Dipendente, null=True, blank=True, on_delete=models.CASCADE, related_name='documenti',
                                   help_text='vuoto = per tutti')
    presa_visione = models.BooleanField('chiedi la presa visione', default=False)
    caricato_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    caricato_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = 'documenti'
        ordering = ['-caricato_il']

    def __str__(self):
        return self.titolo


class PresaVisione(models.Model):
    documento = models.ForeignKey(Documento, on_delete=models.CASCADE, related_name='prese_visione')
    dipendente = models.ForeignKey(Dipendente, on_delete=models.CASCADE, related_name='prese_visione')
    il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = 'prese visione'
        constraints = [models.UniqueConstraint(fields=['documento', 'dipendente'], name='una_presa_visione')]


class IscrizionePush(models.Model):
    """Un telefono che ha accettato le notifiche."""

    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='iscrizioni_push')
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    creata_il = models.DateTimeField(auto_now_add=True)


class ChiaviPush(models.Model):
    """Chiavi VAPID generate dall'app al primo uso: niente segreti da copiare su Railway."""

    privata_pem = models.TextField()
    pubblica = models.CharField(max_length=200)


class BloccoAccesso(models.Model):
    """Tentativi di accesso sbagliati, per nome utente ("u:...") e per indirizzo di rete ("ip:...")."""

    chiave = models.CharField(max_length=200, unique=True)
    tentativi = models.PositiveIntegerField(default=0)
    bloccato_fino = models.DateTimeField(null=True, blank=True)
    aggiornato_il = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'blocco accesso'
        verbose_name_plural = 'blocchi accesso'


# ================================================================ manutenzione
# Registro di macchine e mezzi, ordini di lavoro (guasti e programmate), ricambi e ordini.


class Luogo(models.TextChoices):
    # le aree di lavoro dell'azienda, in quest'ordine, su ogni schermata dove si sceglie un'area (Giulia, 24/11/2026)
    IMP1 = 'IMP1', 'Impianto 1'
    IMP2 = 'IMP2', 'Impianto 2'  # linee Incolore e Scarto
    METALLI = 'METALLI', 'Metalli'
    ROTOVAGLIO = 'ROTOVAGLIO', 'Rotovaglio'
    GRANELLA = 'GRANELLA', 'Granella'
    SABBIA = 'SABBIA', 'Sabbia'
    PIAZZALE = 'PIAZZALE', 'Piazzale'
    OFFICINA = 'OFFICINA', 'Officina'
    MAGAZZINO = 'MAGAZZINO', 'Magazzino'
    ANALISI = 'ANALISI', 'Laboratorio Analisi'
    MEZZI = 'MEZZI', 'Mezzi Interni'
    ESTERNI = 'ESTERNI', 'Mezzi Esterni'


class CentroCosto(models.TextChoices):
    """Centri di costo della contabilità analitica (proposta di settembre 2026)."""
    IMP1 = 'IMP1', 'Impianto 1'
    IMP2 = 'IMP2', 'Impianto 2'
    SABBIA = 'SABBIA', 'Sabbia (Superbi)'
    METALLI = 'METALLI', 'Metalli'
    TRASPORTI = 'TRASPORTI', 'Trasporti'
    TRASP_ENT = 'TRASP_ENT', 'Trasporti in entrata'
    TRASP_USC = 'TRASP_USC', 'Trasporti in uscita'
    PIAZZALE = 'PIAZZALE', 'Piazzale'
    GENERALI = 'GENERALI', 'Generali'


class Macchina(models.Model):
    class Tipo(models.TextChoices):
        IMPIANTO = 'IMPIANTO', 'Macchinario / attrezzatura'
        MEZZO = 'MEZZO', 'Mezzo'
        SEGNALETICA = 'SEGNALETICA', 'Segnaletica e Cartelli'

    codice = models.CharField(max_length=20, unique=True)
    nome = models.CharField(max_length=80)
    tipo = models.CharField(max_length=12, choices=Tipo.choices, default=Tipo.IMPIANTO)
    categoria = models.CharField(max_length=40, blank=True, help_text='Es. pala gommata, muletto, nastro, vaglio')
    luogo = models.CharField(max_length=10, choices=Luogo.choices)
    centro_costo = models.CharField('centro di costo', max_length=10, choices=CentroCosto.choices, blank=True)
    marca = models.CharField(max_length=40, blank=True)
    modello = models.CharField(max_length=60, blank=True)
    matricola = models.CharField('matricola / targa', max_length=40, blank=True)
    anno = models.PositiveSmallIntegerField(null=True, blank=True)
    contaore = models.PositiveIntegerField('ore motore', null=True, blank=True)
    note = models.TextField(blank=True)
    attiva = models.BooleanField(default=True)
    esempio = models.BooleanField(default=False, help_text="Macchina d'esempio, da togliere quando arriva l'elenco vero")

    class Meta:
        verbose_name_plural = 'macchine'
        ordering = ['luogo', 'tipo', 'nome']

    def __str__(self):
        return f'{self.nome} ({self.get_luogo_display()})'

    @property
    def icona(self):
        c = self.categoria.lower()
        for parola, emoji in (('specchi', '🪞'), ('cartell', '🪧'), ('segnal', '🪧'), ('carbur', '⛽'), ('gasolio', '⛽'), ('pala', '🚜'), ('escavat', '🚜'), ('muletto', '🏗️'), ('camion', '🚛'),
                              ('nastro', '➰'), ('vaglio', '🔩'), ('tritur', '⚙️'), ('pressa', '🗜️'),
                              ('compress', '💨'), ('separat', '🧲'), ('pesa', '⚖️')):
            if parola in c:
                return emoji
        return '🚜' if self.tipo == self.Tipo.MEZZO else '⚙️'


class Intervento(models.Model):
    """Ordine di lavoro: un guasto segnalato o una manutenzione programmata."""

    class Tipo(models.TextChoices):
        GUASTO = 'GUASTO', 'Guasto'
        PROGRAMMATA = 'PROGRAMMATA', 'Programmata'
        LAVORO = 'LAVORO', 'Manutenzione completata'  # ripristino o sostituzione registrato senza segnalazione

    class Priorita(models.IntegerChoices):
        BASSA = 1, 'Bassa'
        NORMALE = 2, 'Normale'
        ALTA = 3, 'Alta'
        URGENTE = 4, 'Urgente'

    class Stato(models.TextChoices):
        SEGNALATA = 'SEGNALATA', 'Da approvare'
        ASSEGNATA = 'ASSEGNATA', 'Assegnata'
        IN_CORSO = 'IN_CORSO', 'In lavorazione'
        ATTESA_PEZZI = 'ATTESA_PEZZI', 'Attesa pezzi'
        COMPLETATA = 'COMPLETATA', 'Riparata'
        RIFIUTATA = 'RIFIUTATA', 'Rifiutata'

    APERTI = [Stato.SEGNALATA, Stato.ASSEGNATA, Stato.IN_CORSO, Stato.ATTESA_PEZZI]

    macchina = models.ForeignKey(Macchina, on_delete=models.PROTECT, related_name='interventi')
    tipo = models.CharField(max_length=12, choices=Tipo.choices, default=Tipo.GUASTO)
    descrizione = models.TextField('cosa succede')
    macchina_ferma = models.BooleanField(default=False)
    priorita = models.PositiveSmallIntegerField(choices=Priorita.choices, default=Priorita.NORMALE)
    stato = models.CharField(max_length=12, choices=Stato.choices, default=Stato.SEGNALATA)
    segnalata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    segnalata_il = models.DateTimeField(default=timezone.now)
    foto_guasto = models.ImageField(upload_to='manutenzione/%Y/%m/', blank=True)
    approvata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    approvata_il = models.DateTimeField(null=True, blank=True)
    assegnata_a = models.ForeignKey('Dipendente', null=True, blank=True, on_delete=models.SET_NULL, related_name='interventi')
    iniziata_il = models.DateTimeField(null=True, blank=True)
    completata_il = models.DateTimeField(null=True, blank=True)
    completata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    lavoro_svolto = models.TextField(blank=True)
    foto_riparazione = models.ImageField(upload_to='manutenzione/%Y/%m/', blank=True)
    ore_lavoro = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    motivo_rifiuto = models.CharField(max_length=300, blank=True)
    # quando farlo (es. "domani mattina") e se va portato fuori (officina o fornitore esterno)
    da_fare_il = models.DateField('da fare il', null=True, blank=True)
    collaboratori = models.ManyToManyField('Dipendente', blank=True, related_name='interventi_in_squadra')
    tipo_lavoro = models.CharField(max_length=12, blank=True, choices=[
        ('RIPARAZIONE', 'Riparazione'), ('SOSTITUZIONE', 'Sostituzione'), ('PEZZO', 'Pezzo sistemato'),
        ('MONTAGGIO', 'Montaggio'), ('CONTROLLO', 'Controllo'),
    ])
    pezzo = models.CharField('quale pezzo', max_length=100, blank=True)
    video = models.FileField(upload_to='manutenzione/video/%Y/%m/', blank=True)
    officina_esterna = models.CharField('riparazione esterna presso', max_length=80, blank=True)
    piano = models.ForeignKey('ManutenzioneProgrammata', null=True, blank=True, on_delete=models.SET_NULL, related_name='interventi')
    # costi: i pezzi si calcolano dai ricambi usati; qui la manutenzione o il servizio della ditta esterna
    costo_esterno = models.DecimalField('costo ditta esterna €', max_digits=9, decimal_places=2, null=True, blank=True)
    report_esterno = models.FileField('report della ditta esterna', upload_to='manutenzione/report/%Y/%m/', blank=True)

    class Meta:
        verbose_name_plural = 'interventi'
        ordering = ['-priorita', 'segnalata_il']

    def __str__(self):
        return f'#{self.pk} {self.macchina.nome}'

    @property
    def aperto(self):
        return self.stato in self.APERTI

    @property
    def classe_stato(self):
        return {
            'SEGNALATA': 'attesa', 'ASSEGNATA': 'blu', 'IN_CORSO': 'blu', 'ATTESA_PEZZI': 'viola',
            'COMPLETATA': 'ok', 'RIFIUTATA': 'spento',
        }[self.stato]

    @property
    def etichetta_stato(self):
        if self.tipo == self.Tipo.LAVORO:
            return 'Fatto'
        if self.stato == self.Stato.SEGNALATA and self.tipo == self.Tipo.PROGRAMMATA:
            return 'Da assegnare'
        return self.get_stato_display()

    @staticmethod
    def _nome(utente):
        if utente is None:
            return ''
        dip = getattr(utente, 'dipendente', None)
        return dip.nome_breve if dip else 'Ufficio'

    @property
    def chi_ha_segnalato(self):
        if self.segnalata_da_id:
            return self._nome(self.segnalata_da)
        return 'Programmata' if self.tipo == self.Tipo.PROGRAMMATA else ''

    @property
    def chi_ha_approvato(self):
        return self._nome(self.approvata_da)

    @property
    def chi_ha_sistemato(self):
        if self.completata_da_id:
            return self._nome(self.completata_da)
        return self.assegnata_a.nome_breve if self.assegnata_a_id and self.stato == self.Stato.COMPLETATA else ''

    @property
    def titolo_lavoro(self):
        """Per i lavori registrati: "Pezzo sistemato · Rete vaglio"."""
        parti = [self.get_tipo_lavoro_display()] if self.tipo_lavoro else []
        if self.pezzo:
            parti.append(self.pezzo)
        return ' · '.join(parti)

    @property
    def squadra(self):
        """Chi ha sistemato, con i colleghi che hanno aiutato: "Gentile Fabrizio con Di Girolamo Francesco"."""
        nomi = [d.nome_breve for d in self.collaboratori.all()]
        chi = self.chi_ha_sistemato
        return f"{chi} con {', '.join(nomi)}" if chi and nomi else chi

    @property
    def ore_fermo(self):
        """Ore di macchina ferma, dalla segnalazione alla riparazione (o a ora se ancora aperta)."""
        if not self.macchina_ferma:
            return 0
        fine = self.completata_il or timezone.now()
        return round((fine - self.segnalata_il).total_seconds() / 3600, 1)


def _costi_intervento(self):
    """{'pezzi', 'esterno', 'totale', 'senza_prezzo'}: senza_prezzo = pezzi usati di cui non si conosce il costo."""
    usati = list(self.ricambi_usati.all())
    pezzi = sum((p.costo for p in usati if p.costo is not None), Decimal('0'))
    esterno = self.costo_esterno or Decimal('0')
    return {'pezzi': pezzi, 'esterno': esterno, 'totale': pezzi + esterno,
            'senza_prezzo': [p.nome for p in usati if p.costo is None]}


Intervento.costi = property(_costi_intervento)


class FotoIntervento(models.Model):
    """Foto in più di un intervento (es. prima, durante e dopo una sostituzione)."""

    intervento = models.ForeignKey(Intervento, on_delete=models.CASCADE, related_name='altre_foto')
    foto = models.ImageField(upload_to='manutenzione/%Y/%m/')
    caricata_il = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['pk']


class EventoIntervento(models.Model):
    """Diario dell'intervento: cambi di stato e note di chi ci lavora."""

    intervento = models.ForeignKey(Intervento, on_delete=models.CASCADE, related_name='eventi')
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    testo = models.CharField(max_length=500)
    nota = models.BooleanField(default=False)  # scritta a mano (non un cambio di stato)
    creato_il = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['creato_il', 'pk']


class Ricambio(models.Model):
    codice = models.CharField(max_length=40, blank=True)
    nome = models.CharField(max_length=100)
    fornitore = models.CharField(max_length=80, blank=True)
    scorta = models.IntegerField(default=0)
    scorta_minima = models.PositiveIntegerField(default=0)
    unita = models.CharField(max_length=8, default='pz')
    ubicazione = models.CharField('dove si trova', max_length=60, blank=True)
    costo = models.DecimalField('costo unitario €', max_digits=9, decimal_places=2, null=True, blank=True)
    macchine = models.ManyToManyField(Macchina, blank=True, related_name='ricambi')
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = 'ricambi'
        ordering = ['nome']

    def __str__(self):
        return f'{self.nome}{f" ({self.codice})" if self.codice else ""}'

    @property
    def sotto_scorta(self):
        return self.scorta <= self.scorta_minima and self.scorta_minima > 0


class RicambioUsato(models.Model):
    intervento = models.ForeignKey(Intervento, on_delete=models.CASCADE, related_name='ricambi_usati')
    ricambio = models.ForeignKey(Ricambio, null=True, blank=True, on_delete=models.SET_NULL, related_name='usi')
    descrizione = models.CharField(max_length=100, blank=True)
    quantita = models.PositiveIntegerField(default=1)
    # copiato dal magazzino quando il pezzo viene usato (se il costo cambia dopo, l'intervento resta com'era)
    costo_unitario = models.DecimalField('costo unitario €', max_digits=9, decimal_places=2, null=True, blank=True)

    @property
    def nome(self):
        return self.ricambio.nome if self.ricambio else self.descrizione

    @property
    def costo(self):
        unitario = self.costo_unitario if self.costo_unitario is not None else (self.ricambio.costo if self.ricambio else None)
        return unitario * self.quantita if unitario is not None else None


class OrdineRicambio(models.Model):
    class Stato(models.TextChoices):
        RICHIESTO = 'RICHIESTO', 'Da approvare'
        APPROVATO = 'APPROVATO', 'Da ordinare'
        ORDINATO = 'ORDINATO', 'Ordinato'
        ARRIVATO = 'ARRIVATO', 'Arrivato'
        ANNULLATO = 'ANNULLATO', 'Annullato'

    intervento = models.ForeignKey(Intervento, null=True, blank=True, on_delete=models.SET_NULL, related_name='ordini')
    macchina = models.ForeignKey(Macchina, null=True, blank=True, on_delete=models.SET_NULL, related_name='ordini')
    ricambio = models.ForeignKey(Ricambio, null=True, blank=True, on_delete=models.SET_NULL, related_name='ordini')
    descrizione = models.CharField('pezzo', max_length=120, blank=True)
    quantita = models.PositiveIntegerField(default=1)
    urgente = models.BooleanField(default=False)
    nota = models.CharField(max_length=300, blank=True)
    foto = models.ImageField(upload_to='manutenzione/%Y/%m/', blank=True)
    stato = models.CharField(max_length=10, choices=Stato.choices, default=Stato.RICHIESTO)
    richiesto_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    richiesto_il = models.DateTimeField(default=timezone.now)
    approvato_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    fornitore = models.CharField(max_length=80, blank=True)
    ordinato_il = models.DateTimeField(null=True, blank=True)
    arrivato_il = models.DateTimeField(null=True, blank=True)
    dove = models.CharField('dove si trova', max_length=80, blank=True)

    class Meta:
        verbose_name = 'ordine ricambio'
        verbose_name_plural = 'ordini ricambi'
        ordering = ['-urgente', '-richiesto_il']

    @property
    def nome(self):
        return self.ricambio.nome if self.ricambio else self.descrizione

    @property
    def numero(self):
        """Numero dell'ordine da citare al fornitore e in ufficio (es. 0042)."""
        return f'{self.pk:04d}' if self.pk else ''

    @property
    def classe_stato(self):
        return {'RICHIESTO': 'attesa', 'APPROVATO': 'attesa', 'ORDINATO': 'blu', 'ARRIVATO': 'ok', 'ANNULLATO': 'spento'}[self.stato]

    @property
    def aperto(self):
        return self.stato in (self.Stato.RICHIESTO, self.Stato.APPROVATO, self.Stato.ORDINATO)


class ManutenzioneProgrammata(models.Model):
    """Manutenzione periodica: alla scadenza diventa un intervento da assegnare."""

    macchina = models.ForeignKey(Macchina, on_delete=models.CASCADE, related_name='programmate')
    attivita = models.CharField('attività', max_length=120)
    istruzioni = models.TextField(blank=True, help_text='Una riga per ogni controllo da fare')
    ogni_giorni = models.PositiveSmallIntegerField('ogni quanti giorni')
    ultima = models.DateField('ultima volta', null=True, blank=True)
    attiva = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'manutenzione programmata'
        verbose_name_plural = 'manutenzioni programmate'
        ordering = ['macchina__luogo', 'macchina__nome']

    def __str__(self):
        return f'{self.attivita} · {self.macchina.nome}'

    @property
    def prossima(self):
        if self.ultima is None:
            return timezone.localdate()
        return self.ultima + timedelta(days=self.ogni_giorni)

    @property
    def righe_istruzioni(self):
        return [r.strip() for r in self.istruzioni.splitlines() if r.strip()]


class FermoImpianto(models.Model):
    """Interruzione di un intero impianto (es. rottura nastro, tramoggia bloccata) fino alla ripartenza."""

    IMPIANTI = [('IMP1', 'Impianto 1'), ('IMP2', 'Impianto 2'), ('SABBIA', 'Sabbia'), ('METALLI', 'Metalli')]

    class Causa(models.TextChoices):
        NASTRO = 'NASTRO', 'Rottura nastro'
        TRAMOGGIA = 'TRAMOGGIA', 'Blocco tramoggia'
        MACCHINA = 'MACCHINA', 'Guasto a una macchina'
        CORRENTE = 'CORRENTE', 'Alimentazione esterna (corrente)'
        MANUTENZ = 'MANUTENZ', 'Manutenzione'  # fermo per una manutenzione in corso (tasto del Capo Turno)
        ALTRO = 'ALTRO', 'Altro guasto'

    impianto = models.CharField(max_length=10, choices=IMPIANTI)
    causa = models.CharField(max_length=10, choices=Causa.choices)
    macchina = models.ForeignKey(Macchina, null=True, blank=True, on_delete=models.SET_NULL, related_name='fermi')
    descrizione = models.CharField('cosa è successo', max_length=500, blank=True)
    foto = models.ImageField(upload_to='manutenzione/%Y/%m/', blank=True)
    fermo_dal = models.DateTimeField(default=timezone.now)
    segnalato_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    intervento = models.ForeignKey(Intervento, null=True, blank=True, on_delete=models.SET_NULL, related_name='fermi')
    ripartito_il = models.DateTimeField(null=True, blank=True)
    ripartenza_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    sistemazione = models.CharField('cosa è stato sistemato', max_length=500, blank=True)
    foto_ripartenza = models.ImageField(upload_to='manutenzione/%Y/%m/', blank=True)

    class Meta:
        verbose_name = 'fermo impianto'
        verbose_name_plural = 'fermi impianto'
        ordering = ['-fermo_dal']

    def __str__(self):
        return f'{self.get_impianto_display()} fermo dal {timezone.localtime(self.fermo_dal):%d/%m %H:%M}'

    @property
    def in_corso(self):
        return self.ripartito_il is None

    @property
    def minuti(self):
        fine = self.ripartito_il or timezone.now()
        return max(0, int((fine - self.fermo_dal).total_seconds() // 60))

    @property
    def durata(self):
        m = self.minuti
        return f'{m // 60} h {m % 60:02d} min' if m >= 60 else f'{m} min'

    @property
    def chi_ha_segnalato(self):
        return Intervento._nome(self.segnalato_da)

    @property
    def chi_ha_fatto_ripartire(self):
        return Intervento._nome(self.ripartenza_da)


class Comunicazione(models.Model):
    """Comunicazione del responsabile (o di Capi Turno e manutentori): qualità, procedure, controlli,
    mezzi non disponibili. Si segue fino a "risolta", con le risposte di chi se ne occupa."""

    class Tipo(models.TextChoices):
        QUALITA = 'QUALITA', 'Qualità e produzione'
        PROCEDURA = 'PROCEDURA', 'Procedura da rivedere'
        CONTROLLO = 'CONTROLLO', 'Controllo / stato di usura'
        INDISPONIBILE = 'INDISPONIBILE', 'Mezzo o macchina non disponibile'
        FERMO = 'FERMO', 'Fermo impianto programmato'

    class Motivo(models.TextChoices):
        PULIZIA = 'PULIZIA', 'Pulizia'
        MANUTENZIONE = 'MANUTENZIONE', 'Manutenzione'
        PEZZI = 'PEZZI', 'Sostituzione pezzi'
        MACCHINE = 'MACCHINE', 'Sostituzione macchine'

    class A(models.TextChoices):
        TUTTI = 'TUTTI', 'Tutti'
        CAPITURNO = 'CAPITURNO', 'Capi Turno'
        MANUTENTORI = 'MANUTENTORI', 'Manutentori'
        PALISTI = 'PALISTI', 'Utilizzatori delle pale'

    class Stato(models.TextChoices):
        APERTA = 'APERTA', 'Aperta'
        IN_GESTIONE = 'IN_GESTIONE', 'In gestione'
        RISOLTA = 'RISOLTA', 'Risolta'

    tipo = models.CharField(max_length=14, choices=Tipo.choices)
    testo = models.TextField()
    luogo = models.CharField(max_length=10, choices=Luogo.choices, blank=True)
    fascia = models.CharField('turno', max_length=5, blank=True, choices=[('1T', '1° turno'), ('2T', '2° turno'), ('N', 'Notturno')])
    macchina = models.ForeignKey(Macchina, null=True, blank=True, on_delete=models.SET_NULL, related_name='comunicazioni')
    dal = models.DateTimeField(null=True, blank=True)
    al = models.DateTimeField(null=True, blank=True)
    destinatari = models.CharField(max_length=12, choices=A.choices, default=A.TUTTI)
    motivo = models.CharField(max_length=12, choices=Motivo.choices, blank=True)
    urgente = models.BooleanField(default=False)
    valore = models.CharField('valore misurato', max_length=60, blank=True)
    video = models.FileField(upload_to='manutenzione/video/%Y/%m/', blank=True)
    stato = models.CharField(max_length=12, choices=Stato.choices, default=Stato.APERTA)
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    creata_il = models.DateTimeField(default=timezone.now)
    in_gestione_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    risolta_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    risolta_il = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = 'comunicazioni'
        ordering = ['-creata_il']

    ICONE = {'QUALITA': '🔬', 'PROCEDURA': '📋', 'CONTROLLO': '🔎', 'INDISPONIBILE': '🚫', 'FERMO': '🛑'}

    @property
    def periodo(self):
        """Per il fermo programmato: "Mer 21 ott, giornata intera" oppure "Mer 21 ott, 2° turno (14–22)"."""
        if not self.dal:
            return ''
        from django.utils.formats import date_format

        giorno = date_format(timezone.localtime(self.dal), 'D j M')
        return f'{giorno}, {self.get_fascia_display()} ({ORARI.get(self.fascia, "")})' if self.fascia else f'{giorno}, giornata intera'

    @property
    def icona(self):
        return self.ICONE.get(self.tipo, '📋')

    @property
    def classe_stato(self):
        return {'APERTA': 'attesa', 'IN_GESTIONE': 'blu', 'RISOLTA': 'ok'}[self.stato]

    @property
    def chi_ha_scritto(self):
        return Intervento._nome(self.autore)

    @property
    def attiva_ora(self):
        adesso = timezone.now()
        return self.tipo in (self.Tipo.INDISPONIBILE, self.Tipo.FERMO) and self.dal and self.al and self.dal <= adesso <= self.al


class FotoComunicazione(models.Model):
    comunicazione = models.ForeignKey(Comunicazione, on_delete=models.CASCADE, related_name='foto')
    foto = models.ImageField(upload_to='manutenzione/%Y/%m/')

    class Meta:
        ordering = ['pk']


class RispostaComunicazione(models.Model):
    comunicazione = models.ForeignKey(Comunicazione, on_delete=models.CASCADE, related_name='risposte')
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    testo = models.CharField(max_length=500)
    creata_il = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['creata_il', 'pk']

    @property
    def chi(self):
        return Intervento._nome(self.autore)


# ================================================================ produzione di fine turno


class ProdottoProduzione(models.Model):
    """Una riga del display della pesa a fine turno (es. "A-MISTO IMP1", "E-BARROTTI")."""

    class Categoria(models.TextChoices):
        PRODOTTO = 'PRODOTTO', 'Prodotto'
        RECUPERO = 'RECUPERO', 'Recupero (ferro, ecc.)'
        SCARTO = 'SCARTO', 'Scarto'

    codice = models.CharField(max_length=4)
    nome = models.CharField(max_length=40)
    impianto = models.CharField(max_length=10, choices=[('IMP1', 'Impianto 1'), ('IMP2', 'Impianto 2')])
    categoria = models.CharField(max_length=10, choices=Categoria.choices, default=Categoria.PRODOTTO)
    ordine = models.PositiveSmallIntegerField(default=0)
    attivo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'prodotto (produzione)'
        verbose_name_plural = 'prodotti (produzione)'
        ordering = ['impianto', 'ordine']

    def __str__(self):
        return f'{self.codice}-{self.nome}'


class ProduzioneTurno(models.Model):
    FASCE = [('1T', '1° turno'), ('2T', '2° turno'), ('N', 'Notturno')]

    data = models.DateField()
    fascia = models.CharField(max_length=2, choices=FASCE)
    inserita_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    inserita_il = models.DateTimeField(default=timezone.now)
    foto = models.ImageField(upload_to='produzione/%Y/%m/', blank=True)
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        verbose_name = 'produzione del turno'
        verbose_name_plural = 'produzione dei turni'
        ordering = ['-data', '-fascia']
        constraints = [models.UniqueConstraint(fields=['data', 'fascia'], name='una_produzione_per_turno')]

    def __str__(self):
        return f'{self.data:%d/%m} {self.get_fascia_display()}'


class RigaProduzione(models.Model):
    produzione = models.ForeignKey(ProduzioneTurno, on_delete=models.CASCADE, related_name='righe')
    prodotto = models.ForeignKey(ProdottoProduzione, on_delete=models.PROTECT)
    tonnellate = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['produzione', 'prodotto'], name='una_riga_per_prodotto')]


# ---------------------------------------------------------------- Statistiche: analisi del prodotto

# inquinanti misurati dalla macchina "Analisi peso inquinanti": (campo, nome, limite in g/t)
INQUINANTI = [
    ('csp', 'CSP', 25),
    ('vetro_ceramico', 'Vetro ceramico', 0),
    ('metallo', 'Metallo', 15),
    ('organico', 'Organico', 250),
    ('plastica', 'Plastica', 250),
    ('cristallo', 'Cristallo', 200),
]


class AnalisiProdotto(models.Model):
    """Un'analisi di laboratorio su un campione (prima finiva come foto nel gruppo WhatsApp)."""

    class Campione(models.TextChoices):
        # i campioni dell'app (Giulia, 10/11/2026); quelli sotto restano per le analisi già inserite
        MISTO_IMP1 = 'MISTO_IMP1', 'Misto'
        MEZZO_IMP1 = 'MEZZO_IMP1', 'Mezzobianco Imp. 1'
        MEZZO_PICVISA = 'MEZZO_PICVISA', 'Mezzobianco Picvisa'
        MEZZO_RW = 'MEZZO_RW', 'Mezzobianco Redwave'
        BIANCO_PICVISA = 'BIANCO_PICVISA', 'Bianco Picvisa'
        BIANCO_RW = 'BIANCO_RW', 'Bianco Redwave'
        MEZZOBIANCO = 'MEZZOBIANCO', 'Mezzobianco'
        BIANCO = 'BIANCO', 'Bianco'
        PICVISA = 'PICVISA', 'Picvisa'
        PIOMBO_BIANCO = 'PIOMBO_BIANCO', 'Piombo bianco'
        PIOMBO_MEZZO = 'PIOMBO_MEZZO', 'Piombo mezzobianco'
        RW = 'RW', 'RW'
        PCV_IMP1 = 'PCV_IMP1', 'PCV impianto 1'
        PCV_IMP2 = 'PCV_IMP2', 'PCV impianto 2'
        MANUALE = 'MANUALE', 'Analisi manuale'

    data = models.DateField()
    fascia = models.CharField(max_length=2, choices=[('1T', '1° turno'), ('2T', '2° turno'), ('N', 'Notturno')], blank=True)
    campione = models.CharField(max_length=14, choices=Campione.choices)
    peso_kg = models.DecimalField('peso del campione (kg)', max_digits=8, decimal_places=3, null=True, blank=True)
    numero = models.PositiveIntegerField('numero campione', null=True, blank=True)
    csp = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    vetro_ceramico = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    metallo = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    organico = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    plastica = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    cristallo = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    foto = models.ImageField(upload_to='analisi/%Y/%m/', blank=True)
    note = models.CharField(max_length=500, blank=True)
    inserita_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    inserita_il = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = 'analisi del prodotto'
        verbose_name_plural = 'analisi del prodotto'
        ordering = ['-data', '-inserita_il']

    def __str__(self):
        return f'{self.data:%d/%m} {self.get_campione_display()}'

    def valori(self):
        """[(nome, grammi, g/t, limite, fuori limite)] — g/t = grammi sul peso del campione in tonnellate."""
        righe = []
        for campo, nome, limite in INQUINANTI:
            g = getattr(self, campo)
            if g is None:
                continue
            gt = (g * 1000 / self.peso_kg) if self.peso_kg else None
            righe.append({'campo': campo, 'nome': nome, 'g': g, 'gt': gt, 'limite': limite, 'fuori': gt is not None and gt > limite})
        return righe

    @property
    def fuori_limite(self):
        return [v for v in self.valori() if v['fuori']]


class ConversazioneAssistente(models.Model):
    """La chat con l'assistente digitale: messaggi nel formato dell'API e azioni in attesa di conferma."""

    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='conversazioni')
    messaggi = models.JSONField(default=list)
    proposte = models.JSONField(default=list)
    foto = models.ImageField(upload_to='assistente/%Y/%m/', blank=True)  # ultima foto allegata con 📷
    creata_il = models.DateTimeField(auto_now_add=True)
    aggiornata_il = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'conversazione con l\'assistente'
        verbose_name_plural = 'conversazioni con l\'assistente'
        ordering = ['-aggiornata_il']

    def __str__(self):
        return f'{self.utente} {self.creata_il:%d/%m %H:%M}'

    def per_lo_schermo(self):
        """Solo i testi da mostrare: domande dell'utente e risposte dell'assistente."""
        righe = []
        for m in self.messaggi:
            c = m['content']
            if m['role'] == 'user' and isinstance(c, list) and any(b.get('type') == 'image' for b in c):
                righe.append({'chi': 'io', 'testo': '📷 ' + next((b['text'] for b in c if b.get('type') == 'text'), '').replace(' [foto allegata]', '')})
            elif m['role'] == 'user' and isinstance(c, str) and not c.startswith('['):
                righe.append({'chi': 'io', 'testo': c})
            elif m['role'] == 'user' and isinstance(c, str):
                righe.append({'chi': 'esito', 'testo': c.strip('[]')})
            elif m['role'] == 'assistant' and isinstance(c, list):
                testo = '\n'.join(b.get('text', '') for b in c if b.get('type') == 'text').strip()
                if testo:
                    righe.append({'chi': 'bot', 'testo': testo})
        return righe


class AvvisoPulizia(models.Model):
    """Gli avvisi automatici già mandati (uno per voce, giorno e turno), così non partono due volte."""

    chiave = models.CharField(max_length=80, unique=True)
    inviato_il = models.DateTimeField(auto_now_add=True)
    # ripetizioni ogni 15 minuti finché nessuno risponde, e «Ricordamelo tra» (Giulia, 21/11/2026)
    ultimo_il = models.DateTimeField(null=True, blank=True)
    rimanda_al = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'avviso pulizia inviato'
        verbose_name_plural = 'avvisi pulizie inviati'


def percorso_foto_straordinaria(istanza, nome):
    return f'pulizie/richieste/{timezone.now():%Y/%m}/{timezone.now():%d%H%M%S}.jpg'


class Straordinaria(models.Model):
    """Pulizia chiesta al responsabile piazzale (Giulia, 13/11/2026): la chiedono tutti tranne il RP stesso
    (operai, Capi Turno, responsabile impianto…); il RP la approva e la assegna a chi di dovere, oppure la rifiuta."""

    class Tipo(models.TextChoices):
        RICHIESTA = 'RICHIESTA', 'Richiesta di pulizia'
        STRAORDINARIA = 'STRAORDINARIA', 'Pulizia straordinaria'

    class Stato(models.TextChoices):
        ATTESA = 'ATTESA', 'Da approvare'
        INOLTRATA = 'INOLTRATA', 'Approvata e assegnata'
        RIFIUTATA = 'RIFIUTATA', 'Non approvata'

    tipo = models.CharField(max_length=14, choices=Tipo.choices, default=Tipo.STRAORDINARIA)
    foto = models.ImageField('foto di cosa va pulito', upload_to=percorso_foto_straordinaria, blank=True)

    luogo = models.CharField(max_length=10)
    giorno = models.DateField()
    turno = models.CharField(max_length=2)
    testo = models.CharField(max_length=1000)
    chiesta_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    chiesta_il = models.DateTimeField(auto_now_add=True)
    stato = models.CharField(max_length=10, choices=Stato.choices, default=Stato.ATTESA)
    gestita_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    gestita_il = models.DateTimeField(null=True, blank=True)
    # la pulizia assegnata dal RP, per seguirla nell'archivio «Richieste di pulizia» (Giulia, 25/11/2026)
    pulizia = models.ForeignKey('Pulizia', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    # «Richiedi pulizia» unico (Giulia, 01/12/2026): durata (0 = turno intero) e a chi la proporrebbe chi la chiede
    durata = models.PositiveSmallIntegerField(null=True, blank=True)
    proposta_a = models.ForeignKey('Turno', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    @property
    def durata_testo(self):
        return dict(DURATE_PULIZIA).get(self.durata, '') if self.durata is not None else ''

    class Meta:
        verbose_name = 'pulizia chiesta al responsabile piazzale'
        verbose_name_plural = 'pulizie chieste al responsabile piazzale'
        ordering = ['-chiesta_il']

    def __str__(self):
        return f'{self.giorno:%d/%m} {self.turno} · {self.testo[:40]}'


class ArchivioPulizie(models.Model):
    """Le settimane delle pulizie già scaricate nell'archivio della cartella condivisa (Giulia, 22/11/2026):
    servono per sapere quali foto e video sono al sicuro e si possono togliere dall'app."""

    lunedi = models.DateField(unique=True)
    scaricato_il = models.DateTimeField(auto_now=True)
    pulizie = models.PositiveIntegerField(default=0)
    file = models.PositiveIntegerField('foto e video', default=0)
    byte = models.PositiveBigIntegerField(default=0)
    da = models.CharField('scaricato da', max_length=60, blank=True)

    class Meta:
        verbose_name = 'settimana delle pulizie archiviata'
        verbose_name_plural = 'settimane delle pulizie archiviate'
        ordering = ['-lunedi']

    def __str__(self):
        return f'Pulizie dal {self.lunedi:%d/%m/%Y}'


def percorso_foto_notturna(istanza, nome):
    return f'pulizie/notturne/{istanza.giorno:%Y/%m}/{istanza.giorno:%d}-{timezone.now():%H%M%S%f}.jpg'


class VoceNotturna(models.Model):
    """La lista delle pulizie della notte (Giulia, 01/12/2026): il RP (se manca, il Capo Turno del Notturno) scrive
    area, titolo, descrizione e foto; con «Manda la lista» ogni voce diventa una pulizia del Capo Turno del Notturno,
    che la passa a chi è in squadra."""

    giorno = models.DateField()
    luogo = models.CharField(max_length=10)
    titolo = models.CharField(max_length=100)
    descrizione = models.CharField(max_length=300, blank=True)
    foto = models.ImageField(upload_to=percorso_foto_notturna, blank=True)
    creata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    creata_il = models.DateTimeField(auto_now_add=True)
    pulizia = models.ForeignKey('Pulizia', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        verbose_name = 'voce delle pulizie della notte'
        verbose_name_plural = 'voci delle pulizie della notte'
        ordering = ['giorno', 'creata_il']

    def __str__(self):
        return f'{self.giorno:%d/%m} · {self.titolo}'


# ================================================================ trasporti
# Step 1 del piano Trasporti sul modello DOT (richiesta #58, Giulia 02/12/2026): le anagrafiche.
# Gli autisti dipendenti vengono dal file turni (mansione Autista o turni nell'area Trasporti);
# qui stanno gli autisti esterni, i mezzi (dallo scadenziario della Logistica), i clienti e i luoghi.
# I dati veri li prepara il collega della logistica: i campi che mancano restano vuoti («da definire»).


class AutistaEsterno(models.Model):
    nome = models.CharField(max_length=100)
    ditta = models.CharField(max_length=100, blank=True)
    telefono = models.CharField(max_length=30, blank=True)
    targa_abituale = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    # Giulia, 02/12/2026: agli esterni il programma arriva come messaggio pronto da copiare; il responsabile della
    # logistica sceglie se mandarlo su WhatsApp (i meno strutturati) o per email (i più strutturati)
    canale = models.CharField('canale preferito', max_length=8, choices=[('WHATSAPP', 'WhatsApp'), ('EMAIL', 'Email')], default='WHATSAPP')
    vettore = models.ForeignKey('Vettore', null=True, blank=True, on_delete=models.SET_NULL, related_name='autisti',
                                help_text='la ditta di trasporto per cui guida')
    note = models.CharField(max_length=300, blank=True)
    attivo = models.BooleanField(default=True)
    esempio = models.BooleanField(default=False, help_text="Dato d'esempio, da togliere quando arrivano i dati veri")

    class Meta:
        verbose_name = 'autista esterno'
        verbose_name_plural = 'autisti esterni'
        ordering = ['ditta', 'nome']

    def __str__(self):
        return f'{self.nome} ({self.ditta})' if self.ditta else self.nome


class MezzoTrasporto(models.Model):
    class Tipo(models.TextChoices):
        TRATTORE = 'TRATTORE', 'Trattore stradale'
        AUTOCARRO = 'AUTOCARRO', 'Autocarro'
        CISTERNA = 'CISTERNA', 'Cisterna / silos'
        VASCA = 'VASCA', 'Vasca'
        SEMIRIMORCHIO = 'SEMIRIM', 'Semirimorchio'
        RIMORCHIO = 'RIMORCHIO', 'Rimorchio'

    targa = models.CharField(max_length=20, unique=True)
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    marca = models.CharField(max_length=60, blank=True)
    modello = models.CharField(max_length=60, blank=True)
    portata_t = models.DecimalField('portata (t)', max_digits=5, decimal_places=1, null=True, blank=True)
    carica = models.CharField('cosa carica', max_length=120, blank=True, help_text='es. sabbia di vetro, soda, MPS')
    revisione = models.DateField('scadenza revisione', null=True, blank=True)
    assicurazione = models.DateField('scadenza assicurazione', null=True, blank=True)
    compagnia = models.CharField('compagnia assicurazione', max_length=60, blank=True)
    polizza = models.CharField('numero polizza', max_length=40, blank=True)
    tassa = models.DateField('scadenza tassa', null=True, blank=True)
    codice_gps = models.CharField('codice GPS (Tracker One)', max_length=40, blank=True)
    macchina = models.ForeignKey('Macchina', null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                 help_text='la stessa macchina nel registro della Manutenzione')
    note = models.CharField(max_length=300, blank=True)
    attivo = models.BooleanField(default=True)
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'mezzo dei trasporti'
        verbose_name_plural = 'mezzi dei trasporti'
        ordering = ['tipo', 'targa']

    def __str__(self):
        return f'{self.targa} · {self.get_tipo_display()}'

    def scadenze(self):
        """Le scadenze che ci sono, dalla più vicina: [(nome, data, giorni)]."""
        oggi = timezone.localdate()
        voci = [(n, d) for n, d in (('Revisione', self.revisione), ('Assicurazione', self.assicurazione), ('Tassa', self.tassa)) if d]
        return sorted(((n, d, (d - oggi).days) for n, d in voci), key=lambda v: v[1])

    def prossima_scadenza(self):
        s = self.scadenze()
        return s[0] if s else None


class ClienteTrasporti(models.Model):
    class Tipo(models.TextChoices):
        SARCO = 'SARCO', 'Sarco'
        TERZI = 'TERZI', 'Conto terzi'

    class Fatturazione(models.TextChoices):
        DA_DEFINIRE = '', 'da definire'
        VIAGGIO = 'VIAGGIO', 'a viaggio'
        TONNELLATA = 'TONNELLATA', 'a tonnellata'
        KM = 'KM', 'a chilometro'
        FISSO = 'FISSO', 'prezzo fisso'

    nome = models.CharField(max_length=100, unique=True)
    tipo = models.CharField(max_length=5, choices=Tipo.choices, default=Tipo.TERZI)
    cosa = models.CharField('cosa trasportiamo', max_length=150, blank=True)
    codice_rifiuto = models.CharField('codice rifiuto (EER)', max_length=20, blank=True)
    fatturazione = models.CharField('come si fattura', max_length=10, choices=Fatturazione.choices, blank=True, default='')
    tariffa = models.DecimalField('tariffa (€)', max_digits=9, decimal_places=2, null=True, blank=True)
    email = models.EmailField('email per gli avvisi', blank=True, help_text='qui arriva il messaggio quando si segnala un ritardo')
    note = models.CharField(max_length=300, blank=True)
    attivo = models.BooleanField(default=True)
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'cliente dei trasporti'
        verbose_name_plural = 'clienti dei trasporti'
        ordering = ['tipo', 'nome']

    def __str__(self):
        return self.nome


# I mezzi che si caricano (la motrice non conta): per luoghi e prodotti. «Cisterna / silos» è il silos.
MEZZI_DI_CARICO = [('VASCA', 'Vasca'), ('CISTERNA', 'Silos / cisterna'), ('SEMIRIM', 'Semirimorchio'), ('RIMORCHIO', 'Rimorchio'), ('AUTOCARRO', 'Autocarro')]
GIORNI_SETTIMANA = [('0', 'lun'), ('1', 'mar'), ('2', 'mer'), ('3', 'gio'), ('4', 'ven'), ('5', 'sab'), ('6', 'dom')]


class Vettore(models.Model):
    """Una ditta di trasporto esterna (Logistica step 1, richiesta #73, riunione del 03/12/2026)."""

    class Accordo(models.TextChoices):
        CONTRATTO = 'CONTRATTO', 'Con contratto'
        SPOT = 'SPOT', 'Spot (su chiamata)'

    class Scarico(models.TextChoices):
        GIORNATA = 'GIORNATA', 'carica e scarica in giornata'
        GIORNO_DOPO = 'DOPO', 'carica oggi, scarica il giorno dopo'
        VARIA = 'VARIA', 'dipende dal viaggio'

    nome = models.CharField(max_length=100, unique=True)
    accordo = models.CharField(max_length=9, choices=Accordo.choices, default=Accordo.SPOT)
    referente = models.CharField(max_length=120, blank=True)
    telefono = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    scarico = models.CharField('come lavora', max_length=8, choices=Scarico.choices, default=Scarico.VARIA,
                               help_text='serve a prevedere quante tonnellate entrano ogni giorno')
    puo_trattenere = models.BooleanField('può tenere il carico un giorno in più', default=False,
                                         help_text='se un giorno entra troppo, gli si può chiedere di aspettare')
    tratte = models.CharField('tratte abituali', max_length=200, blank=True)
    mezzi = models.CharField('mezzi che ha', max_length=200, blank=True, help_text='es. vasche 3, silos 2')
    note = models.CharField(max_length=300, blank=True)
    attivo = models.BooleanField(default=True)
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'vettore'
        verbose_name_plural = 'vettori'
        ordering = ['nome']

    def __str__(self):
        return self.nome


class LuogoTrasporti(models.Model):
    class Tipo(models.TextChoices):
        SEDE = 'SEDE', 'Sede'
        PIATTAFORMA = 'PIATTAF', 'Piattaforma'
        VETRERIA = 'VETRERIA', 'Vetreria'
        IMPIANTO = 'IMPIANTO', 'Altro impianto'
        DISCARICA = 'DISCARICA', 'Discarica'
        PORTO = 'PORTO', 'Porto'
        PIAZZALE = 'PIAZZALE', 'Piazzale'
        CARICO = 'CARICO', 'Altro luogo di carico'
        DESTINAZIONE = 'DEST', 'Altra destinazione'
        INTERNO = 'INTERNO', 'Interno'

    nome = models.CharField(max_length=100, unique=True)
    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.CARICO)
    indirizzo = models.CharField(max_length=200, blank=True)
    latitudine = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitudine = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    raggio_m = models.PositiveIntegerField('zona di arrivo (m)', default=500,
                                           help_text='quando il GPS entra in questa zona, arrivo e partenza si segnano da soli')
    orari = models.CharField(max_length=120, blank=True)
    referente = models.CharField(max_length=120, blank=True)
    telefono = models.CharField(max_length=30, blank=True)
    giorni_apertura = models.CharField('giorni in cui si carica e scarica', max_length=7, default='01234', blank=True)
    come_caricano = models.CharField('come caricano', max_length=120, blank=True, help_text='es. pala gommata, nastro, tramoggia')
    mezzi_ammessi = models.CharField('mezzi che possono caricare qui', max_length=60, blank=True, help_text='vuoto = tutti')
    mezzo_preferito = models.CharField(max_length=10, choices=MEZZI_DI_CARICO, blank=True)
    sosta_gratuita_ore = models.PositiveSmallIntegerField('sosta gratuita (ore)', null=True, blank=True,
                                                          help_text='porti e piazzali: dopo queste ore dal rilascio si paga la sosta')
    note = models.CharField(max_length=300, blank=True)
    attivo = models.BooleanField(default=True)
    esempio = models.BooleanField(default=False)

    def ammessi(self):
        return [m for m in self.mezzi_ammessi.split(',') if m]

    class Meta:
        verbose_name = 'luogo dei trasporti'
        verbose_name_plural = 'luoghi dei trasporti'
        ordering = ['tipo', 'nome']

    def __str__(self):
        return self.nome


class NotaLuogo(models.Model):
    """Una nota per chi pianifica. Senza date vale sempre; con le date è un avviso (lavori, manutenzioni, solo mattina)."""

    class Effetto(models.TextChoices):
        NOTA = 'NOTA', 'solo da sapere'
        FERMO = 'FERMO', 'non si carica né si scarica'
        LIMITATO = 'LIMITATO', 'si lavora con limiti'

    luogo = models.ForeignKey(LuogoTrasporti, on_delete=models.CASCADE, related_name='note_pianificazione')
    testo = models.CharField(max_length=300)
    dal = models.DateField(null=True, blank=True)
    al = models.DateField(null=True, blank=True)
    effetto = models.CharField(max_length=8, choices=Effetto.choices, default=Effetto.NOTA)
    scritta_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    scritta_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'nota del luogo'
        verbose_name_plural = 'note dei luoghi'
        ordering = ['dal', '-scritta_il']

    def __str__(self):
        return self.testo

    @property
    def con_date(self):
        return self.dal is not None


class Omologa(models.Model):
    """L'omologa per conferire lo scarto in una discarica: scade e ha una quantità massima."""

    luogo = models.ForeignKey(LuogoTrasporti, on_delete=models.CASCADE, related_name='omologhe', verbose_name='discarica')
    numero = models.CharField(max_length=60)
    cer = models.CharField('codice CER', max_length=20, blank=True)
    rilasciata_il = models.DateField(null=True, blank=True)
    scadenza = models.DateField()
    quantita_t = models.DecimalField('quantità autorizzata (t)', max_digits=9, decimal_places=1, null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name = 'omologa'
        verbose_name_plural = 'omologhe'
        ordering = ['scadenza']

    def __str__(self):
        return f'{self.numero} · {self.luogo}'


class Prodotto(models.Model):
    """Cosa trasportiamo: rifiuti e prodotti, con i mezzi adatti (riunione logistica 03/12/2026: il mezzo dipende dal
    singolo prodotto e dal sito di carico, non dal codice CER)."""

    class Natura(models.TextChoices):
        RIFIUTO_IN = 'IN', 'Rifiuto in entrata'
        PRODOTTO = 'MPS', 'Prodotto in uscita (MPS)'
        TERZI = 'TERZI', 'Conto terzi'
        GIRATO = 'GIRO', 'Rifiuto girato ad altri impianti'
        SCARTO = 'SCARTO', 'Scarto in discarica'

    nome = models.CharField(max_length=100, unique=True)
    natura = models.CharField(max_length=6, choices=Natura.choices)
    rifiuto = models.BooleanField('è un rifiuto', default=True)
    cer = models.CharField('codice CER', max_length=60, blank=True)
    peso_medio_t = models.DecimalField('peso medio a carico (t)', max_digits=5, decimal_places=1, null=True, blank=True)
    mezzi_ammessi = models.CharField('con quali mezzi', max_length=60, blank=True, help_text='vuoto = tutti')
    mezzo_preferito = models.CharField(max_length=10, choices=MEZZI_DI_CARICO, blank=True)
    note = models.CharField(max_length=300, blank=True)
    attivo = models.BooleanField(default=True)
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'prodotto o rifiuto'
        verbose_name_plural = 'prodotti e rifiuti'
        ordering = ['natura', 'nome']

    def __str__(self):
        return self.nome

    def ammessi(self):
        return [m for m in self.mezzi_ammessi.split(',') if m]


class EccezioneProdotto(models.Model):
    """Per quel prodotto, in quel sito, si usa solo quel mezzo (es. «caricano con la pala: solo vasca»). Vince sempre."""

    prodotto = models.ForeignKey(Prodotto, on_delete=models.CASCADE, related_name='eccezioni')
    luogo = models.ForeignKey(LuogoTrasporti, on_delete=models.CASCADE, related_name='eccezioni_prodotti', verbose_name='sito')
    mezzo = models.CharField('si usa solo', max_length=10, choices=MEZZI_DI_CARICO)
    nota = models.CharField('perché', max_length=200, blank=True)

    class Meta:
        verbose_name = 'eccezione per sito'
        verbose_name_plural = 'eccezioni per sito'
        constraints = [models.UniqueConstraint(fields=['prodotto', 'luogo'], name='eccezione_unica_per_sito')]

    def __str__(self):
        return f'{self.prodotto} · {self.luogo}'


class Servizio(models.Model):
    """Un trasporto, come in DOT (step 2, richiesta #59): cliente, punto di carico, punto di scarico, mezzo e autista.
    Gli autisti interni lo ricevono nell'app (niente WhatsApp, Giulia 02/12/2026); agli esterni il programma
    arriva come messaggio pronto che il responsabile della logistica manda su WhatsApp o per email."""

    class Stato(models.TextChoices):
        PROGRAMMATO = 'PROGRAMMATO', 'Programmato'
        IN_ORARIO = 'IN_ORARIO', 'In orario'
        PROBLEMA = 'PROBLEMA', 'Problema'
        IN_RITARDO = 'IN_RITARDO', 'In ritardo'
        CONCLUSO = 'CONCLUSO', 'Concluso'
        ANNULLATO = 'ANNULLATO', 'Annullato'

    data = models.DateField()
    cliente = models.ForeignKey(ClienteTrasporti, null=True, blank=True, on_delete=models.SET_NULL, related_name='servizi')
    carico = models.ForeignKey(LuogoTrasporti, null=True, blank=True, on_delete=models.SET_NULL, related_name='servizi_carico', verbose_name='punto di carico')
    ora_carico = models.TimeField('posizionamento alle', null=True, blank=True)
    scarico = models.ForeignKey(LuogoTrasporti, null=True, blank=True, on_delete=models.SET_NULL, related_name='servizi_scarico', verbose_name='punto di scarico')
    ora_scarico = models.TimeField('scarico previsto alle', null=True, blank=True)
    cosa = models.CharField('cosa si trasporta', max_length=150, blank=True)
    quantita_t = models.DecimalField('quantità (t)', max_digits=6, decimal_places=1, null=True, blank=True)
    mezzo = models.ForeignKey(MezzoTrasporto, null=True, blank=True, on_delete=models.SET_NULL, related_name='servizi')
    semirimorchio = models.ForeignKey(MezzoTrasporto, null=True, blank=True, on_delete=models.SET_NULL, related_name='servizi_agganciato')
    autista = models.ForeignKey(Dipendente, null=True, blank=True, on_delete=models.SET_NULL, related_name='servizi_trasporto', verbose_name='autista interno')
    autista_esterno = models.ForeignKey(AutistaEsterno, null=True, blank=True, on_delete=models.SET_NULL, related_name='servizi')
    note = models.CharField(max_length=300, blank=True)
    stato = models.CharField(max_length=12, choices=Stato.choices, default=Stato.PROGRAMMATO)
    ritardo_min = models.PositiveSmallIntegerField('ritardo (minuti)', default=0)
    # Giulia 03/12/2026: i FIR sono quasi tutti digitali sul RENTRI (registrati in WinWaste): basta il numero
    numero_fir = models.CharField('numero FIR', max_length=40, blank=True, help_text='il numero del formulario sul RENTRI / WinWaste')
    # Logistica step 4 (richiesta #76): si fattura con la data di arrivo e il peso accettato a destino
    arrivato_il = models.DateField('arrivato a destino il', null=True, blank=True,
                                   help_text='la data in cui il cliente lo accetta: decide il mese della fattura')
    peso_destino_t = models.DecimalField('peso a destino (t)', max_digits=6, decimal_places=1, null=True, blank=True,
                                         help_text='il peso accettato dal cliente: conta per la fattura')
    # semirimorchio in nave da solo (Palermo → Bari/Napoli): in quelle ore il GPS tace e non è un problema (step 6)
    imbarco_il = models.DateTimeField('imbarco (partenza nave)', null=True, blank=True)
    sbarco_il = models.DateTimeField('sbarco previsto', null=True, blank=True)
    inviato_il = models.DateTimeField(null=True, blank=True)
    inviato_con = models.CharField(max_length=8, blank=True)  # APP / WHATSAPP / EMAIL
    letto_il = models.DateTimeField(null=True, blank=True)
    creato_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    creato_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'servizio di trasporto'
        verbose_name_plural = 'servizi di trasporto'
        ordering = ['data', 'ora_carico', 'pk']

    def __str__(self):
        return f'{self.numero} · {self.data:%d/%m}'

    @property
    def numero(self):
        return f'S-{self.pk:04d}' if self.pk else 'S-nuovo'

    @property
    def giorno_fattura(self):
        return self.arrivato_il or self.data

    @property
    def tonnellate_fattura(self):
        return self.peso_destino_t if self.peso_destino_t is not None else self.quantita_t

    @property
    def chi_guida(self):
        if self.autista_id:
            return self.autista.nome_breve
        if self.autista_esterno_id:
            return str(self.autista_esterno)
        return 'da assegnare'

    @property
    def tratta(self):
        return f'{self.carico or "?"} → {self.scarico or "?"}'

    @property
    def mezzi(self):
        return ' + '.join(m.targa for m in (self.mezzo, self.semirimorchio) if m) or 'mezzo da assegnare'

    @property
    def scarico_stimato(self):
        """L'ora di scarico prevista più il ritardo segnalato."""
        if not self.ora_scarico:
            return None
        from datetime import datetime, timedelta

        return (datetime.combine(self.data, self.ora_scarico) + timedelta(minutes=self.ritardo_min)).time()


class EventoServizio(models.Model):
    """Una riga della cronologia del servizio (step 4, richiesta #61): cosa è successo, quando e chi l'ha segnato.
    Con l'app dell'autista (step 5) e il GPS (step 6) arriveranno anche arrivi, carichi e scarichi automatici."""

    class Tipo(models.TextChoices):
        ARRIVO = 'ARRIVO', 'Arrivato al carico'
        CARICO = 'CARICO', 'Carico'
        PROBLEMA = 'PROBLEMA', 'Problema'
        RITARDO = 'RITARDO', 'Ritardo'
        MESSAGGIO = 'MESSAGGIO', "Messaggio all'autista"
        DOCUMENTO = 'DOCUMENTO', 'Documento'
        SCARICO = 'SCARICO', 'Scarico'
        CONCLUSO = 'CONCLUSO', 'Concluso'
        NOTA = 'NOTA', 'Nota'
        MEZZO = 'MEZZO', 'Mezzo'  # cambio camion, aggancio o sgancio del semirimorchio (step 5)

    servizio = models.ForeignKey(Servizio, on_delete=models.CASCADE, related_name='eventi')
    quando = models.DateTimeField(default=timezone.now)
    tipo = models.CharField(max_length=10, choices=Tipo.choices, default=Tipo.NOTA)
    testo = models.CharField(max_length=300)
    # il messaggio pronto per chi non ha l'app (cliente, autista esterno): si copia o si apre in email / WhatsApp
    messaggio = models.TextField(blank=True)
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    # dove era il telefono dell'autista quando ha premuto il tasto (step 5, richiesta #62); vuoto se non l'ha dato
    latitudine = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitudine = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    class Meta:
        verbose_name = 'evento del servizio'
        verbose_name_plural = 'eventi dei servizi'
        ordering = ['quando', 'pk']

    def __str__(self):
        return f'{self.servizio.numero} · {self.get_tipo_display()}'


def percorso_documento_servizio(istanza, nome):
    import os

    est = (os.path.splitext(nome)[1] or '.pdf').lower()[:6]
    return f'trasporti/{timezone.now():%Y/%m}/{istanza.servizio_id}-{istanza.tipo.lower()}-{timezone.now():%H%M%S%f}{est}'


class DocumentoServizio(models.Model):
    """FIR, foto del carico, DDT: dall'ufficio ora, dall'app dell'autista con lo step 5."""

    class Tipo(models.TextChoices):
        FIR = 'FIR', 'FIR · formulario rifiuti'
        FOTO = 'FOTO', 'Foto del carico'
        DDT = 'DDT', 'DDT'
        ALTRO = 'ALTRO', 'Altro'

    servizio = models.ForeignKey(Servizio, on_delete=models.CASCADE, related_name='documenti')
    tipo = models.CharField(max_length=5, choices=Tipo.choices)
    file = models.FileField(upload_to=percorso_documento_servizio)
    nome = models.CharField(max_length=150, blank=True)
    caricato_il = models.DateTimeField(auto_now_add=True)
    caricato_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        verbose_name = 'documento del servizio'
        verbose_name_plural = 'documenti dei servizi'
        ordering = ['caricato_il', 'pk']

    def __str__(self):
        return f'{self.servizio.numero} · {self.get_tipo_display()}'


class PosizioneMezzo(models.Model):
    """Dove era un mezzo e quando (step 6, richiesta #63). Arriva dall'app dell'autista (tasti Carico/Scarico/
    Mezzo/Problema, step 5) e, quando ci sarà l'accesso ai dati dei geolocalizzatori, dal GPS del mezzo."""

    class Fonte(models.TextChoices):
        GPS = 'GPS', 'GPS del mezzo'
        APP = 'APP', "App dell'autista"
        UFFICIO = 'UFFICIO', 'Ufficio'

    mezzo = models.ForeignKey(MezzoTrasporto, on_delete=models.CASCADE, related_name='posizioni')
    servizio = models.ForeignKey(Servizio, null=True, blank=True, on_delete=models.SET_NULL, related_name='posizioni')
    quando = models.DateTimeField(default=timezone.now)
    latitudine = models.DecimalField(max_digits=9, decimal_places=6)
    longitudine = models.DecimalField(max_digits=9, decimal_places=6)
    velocita_kmh = models.PositiveSmallIntegerField('velocità (km/h)', null=True, blank=True)
    fonte = models.CharField(max_length=7, choices=Fonte.choices, default=Fonte.GPS)
    ricevuta_il = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'posizione del mezzo'
        verbose_name_plural = 'posizioni dei mezzi'
        ordering = ['-quando']
        indexes = [models.Index(fields=['mezzo', '-quando'])]

    def __str__(self):
        return f'{self.mezzo.targa} · {timezone.localtime(self.quando):%d/%m %H:%M}'


class Carico(models.Model):
    """Un carico della settimana (Logistica step 2, richiesta #74; riunione logistica del 03/12/2026).

    In entrata: un ritiro di rifiuti da una piattaforma. In uscita: una consegna di prodotto a un cliente (vetreria).
    Passa da Richiesto (la piattaforma o il cliente lo chiede) ad Affidato (a un vettore o a un nostro autista)
    a Ricevuto / Consegnato (con il DDT). Ogni cambio resta nella cronologia, perché il programma cambia durante la settimana."""

    class Verso(models.TextChoices):
        ENTRATA = 'IN', 'In entrata · rifiuti'
        USCITA = 'OUT', 'In uscita · prodotti'

    class Stato(models.TextChoices):
        RICHIESTO = 'RICHIESTO', 'Richiesto'
        AFFIDATO = 'AFFIDATO', 'Affidato'
        PARTITO = 'PARTITO', 'Partito'  # step 4: il camion è uscito con il DDT (in entrata: ha caricato alla piattaforma)
        ARRIVATO = 'ARRIVATO', 'Ricevuto'  # «Consegnato» per quelli in uscita
        ANNULLATO = 'ANNULLATO', 'Annullato'

    verso = models.CharField(max_length=3, choices=Verso.choices, default=Verso.ENTRATA)
    luogo = models.ForeignKey(LuogoTrasporti, on_delete=models.PROTECT, related_name='carichi',
                              help_text='in entrata: dove si ritira; in uscita: dove si consegna')
    cliente = models.ForeignKey(ClienteTrasporti, null=True, blank=True, on_delete=models.SET_NULL, related_name='carichi')
    prodotto = models.ForeignKey(Prodotto, null=True, blank=True, on_delete=models.SET_NULL, related_name='carichi')
    giorno = models.DateField()
    quantita_t = models.DecimalField('tonnellate previste', max_digits=5, decimal_places=1, null=True, blank=True)
    stato = models.CharField(max_length=10, choices=Stato.choices, default=Stato.RICHIESTO)
    vettore = models.ForeignKey(Vettore, null=True, blank=True, on_delete=models.SET_NULL, related_name='carichi')
    autista = models.ForeignKey(Dipendente, null=True, blank=True, on_delete=models.SET_NULL, related_name='carichi', verbose_name='nostro autista')
    numero_ddt = models.CharField('numero DDT o FIR', max_length=40, blank=True)
    partito_il = models.DateField('partito il', null=True, blank=True)
    peso_partenza_t = models.DecimalField('peso caricato (t)', max_digits=5, decimal_places=1, null=True, blank=True)
    # per la fattura contano la data in cui il cliente lo accetta e il peso a destino (riunione logistica 03/12/2026)
    arrivato_il = models.DateField('accettato a destino il', null=True, blank=True)
    peso_arrivato_t = models.DecimalField('peso arrivato (t)', max_digits=5, decimal_places=1, null=True, blank=True)
    servizio = models.ForeignKey(Servizio, null=True, blank=True, on_delete=models.SET_NULL, related_name='carichi')
    # step 3: il vettore che può aspettare scarica un giorno dopo, quando il piazzale è pieno (vuoto = come lavora il vettore)
    arrivo_previsto = models.DateField('scarica da noi il', null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    creato_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    creato_il = models.DateTimeField(default=timezone.now)
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'carico della settimana'
        verbose_name_plural = 'carichi della settimana'
        ordering = ['giorno', 'luogo__nome', 'pk']
        indexes = [models.Index(fields=['verso', 'giorno'])]

    def __str__(self):
        return f'{self.luogo} · {self.giorno:%d/%m}'

    @property
    def nome_stato(self):
        if self.stato == self.Stato.ARRIVATO and self.verso == self.Verso.USCITA:
            return 'Consegnato'
        return self.get_stato_display()

    @property
    def affidato_a(self):
        if self.vettore_id:
            return self.vettore.nome
        if self.autista_id:
            return f'Sarco · {self.autista.nome_breve}'
        return ''


class EventoCarico(models.Model):
    """La cronologia di un carico: chiesto, affidato, spostato di giorno, ricevuto, annullato."""

    carico = models.ForeignKey(Carico, on_delete=models.CASCADE, related_name='eventi')
    quando = models.DateTimeField(default=timezone.now)
    testo = models.CharField(max_length=300)
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        verbose_name = 'evento del carico'
        verbose_name_plural = 'eventi dei carichi'
        ordering = ['-quando', '-pk']

    def __str__(self):
        return self.testo


class ImpostazioniLogistica(models.Model):
    """Una riga sola: la soglia di tonnellate al giorno in piazzale e le consegne dirette stimate (Logistica step 3, richiesta #75)."""

    soglia_t = models.PositiveIntegerField('soglia al giorno (t)', default=1000,
                                           help_text="sopra questa quantità di arrivi in un giorno compare l'avviso")
    dirette_t = models.PositiveIntegerField('consegne dirette stimate al giorno (t)', default=0,
                                            help_text='Comuni e altri che portano il vetro senza preavviso, dal lunedì al venerdì')
    modificate_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    modificate_il = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'impostazioni della logistica'
        verbose_name_plural = 'impostazioni della logistica'

    @classmethod
    def attuali(cls):
        return cls.objects.order_by('pk').first() or cls.objects.create()


def percorso_foto_ddt(istanza, nome):
    import os

    est = (os.path.splitext(nome)[1] or '.jpg').lower()[:6]
    return f'semirimorchi/{timezone.now():%Y/%m}/{istanza.semirimorchio_id}-ddt-{timezone.now():%H%M%S%f}{est}'


class MovimentoSemirimorchio(models.Model):
    """Logistica step 5 (richiesta #77): un tasto dell'autista (o una riga scritta dall'ufficio) sul semirimorchio Sarco.
    Dalla sequenza dei movimenti si sa dove è, se è carico o vuoto, cosa porta e per chi, e quanto resta di sosta gratuita."""

    class Azione(models.TextChoices):
        CARICATO = 'CARICATO', 'Ho caricato'
        LASCIATO = 'LASCIATO', 'Lascio il semirimorchio'
        PRESO = 'PRESO', 'Prendo il semirimorchio'
        SCARICATO = 'SCARICATO', 'Scaricato'

    semirimorchio = models.ForeignKey(MezzoTrasporto, on_delete=models.CASCADE, related_name='movimenti',
                                      limit_choices_to={'tipo': MezzoTrasporto.Tipo.SEMIRIMORCHIO})
    azione = models.CharField(max_length=10, choices=Azione.choices)
    quando = models.DateTimeField(default=timezone.now)
    luogo = models.ForeignKey(LuogoTrasporti, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                              help_text='dove ha caricato, lasciato o scaricato')
    luogo_testo = models.CharField('altro luogo', max_length=120, blank=True, help_text="se il luogo non è nell'elenco")
    prodotto = models.ForeignKey(Prodotto, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    quantita_t = models.DecimalField('tonnellate', max_digits=5, decimal_places=1, null=True, blank=True)
    destinazione = models.ForeignKey(LuogoTrasporti, null=True, blank=True, on_delete=models.SET_NULL, related_name='+',
                                     help_text='per chi è il carico, dove va')
    numero_ddt = models.CharField('numero DDT', max_length=40, blank=True)
    foto_ddt = models.FileField('foto del DDT', upload_to=percorso_foto_ddt, blank=True)
    autista = models.ForeignKey(Dipendente, null=True, blank=True, on_delete=models.SET_NULL, related_name='movimenti_semirimorchi')
    dall_app = models.BooleanField("dall'app dell'autista", default=False)
    note = models.CharField(max_length=200, blank=True)
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'movimento del semirimorchio'
        verbose_name_plural = 'movimenti dei semirimorchi'
        ordering = ['quando', 'pk']

    def __str__(self):
        return f'{self.semirimorchio.targa} · {self.get_azione_display()} · {timezone.localtime(self.quando):%d/%m %H:%M}'

    @property
    def dove(self):
        return self.luogo.nome if self.luogo_id else self.luogo_testo


def percorso_foto_mezzo(istanza, nome):
    import os

    est = (os.path.splitext(nome)[1] or '.jpg').lower()[:6]
    return f'mezzi/{timezone.now():%Y/%m}/{istanza.mezzo_id}-{istanza.tipo.lower()}-{timezone.now():%H%M%S%f}{est}'


class EventoMezzo(models.Model):
    """Logistica step 6 (richiesta #78): presa in consegna del mezzo («in ordine»), danni, incidenti e riparazioni.
    Come nel car sharing: quando l'autista prende un mezzo dice se è in ordine o segnala i danni con la foto.
    Confrontando l'ultimo «in ordine» con il danno si vede dove è successo (es. al porto)."""

    class Tipo(models.TextChoices):
        IN_ORDINE = 'IN_ORDINE', 'Preso in consegna · in ordine'
        DANNO = 'DANNO', 'Danno segnalato'
        INCIDENTE = 'INCIDENTE', 'Incidente in strada'
        RIPARATO = 'RIPARATO', 'Riparato'

    mezzo = models.ForeignKey(MezzoTrasporto, on_delete=models.CASCADE, related_name='eventi_mezzo')
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    quando = models.DateTimeField(default=timezone.now)
    descrizione = models.CharField('cosa', max_length=300, blank=True)
    utilizzabile = models.BooleanField(null=True, blank=True, help_text='danni: «Lo uso lo stesso» (sì) o «Non utilizzabile» (no)')
    luogo = models.ForeignKey(LuogoTrasporti, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    luogo_testo = models.CharField('altro luogo', max_length=120, blank=True)
    latitudine = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitudine = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    foto = models.FileField(upload_to=percorso_foto_mezzo, blank=True)
    foto2 = models.FileField('seconda foto', upload_to=percorso_foto_mezzo, blank=True)
    autista = models.ForeignKey(Dipendente, null=True, blank=True, on_delete=models.SET_NULL, related_name='eventi_mezzi')
    intervento = models.ForeignKey(Intervento, null=True, blank=True, on_delete=models.SET_NULL, related_name='eventi_mezzo',
                                   help_text='la richiesta in Manutenzione aperta dal danno')
    danno = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='riparazioni',
                              help_text='per «Riparato»: il danno che chiude')
    chiuso_il = models.DateTimeField('danno chiuso il', null=True, blank=True)
    dall_app = models.BooleanField("dall'app dell'autista", default=False)
    autore = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'evento del mezzo'
        verbose_name_plural = 'eventi dei mezzi'
        ordering = ['quando', 'pk']

    def __str__(self):
        return f'{self.mezzo.targa} · {self.get_tipo_display()} · {timezone.localtime(self.quando):%d/%m %H:%M}'

    @property
    def dove(self):
        return self.luogo.nome if self.luogo_id else self.luogo_testo

    @property
    def e_danno(self):
        return self.tipo in (self.Tipo.DANNO, self.Tipo.INCIDENTE)

    @property
    def foto_elenco(self):
        """[(1 o 2, è un PDF)] per mostrare le foto con la pagina protetta tr_foto_mezzo."""
        return [(n, f.name.lower().endswith('.pdf')) for n, f in ((1, self.foto), (2, self.foto2)) if f]

    @property
    def chiuso_quando(self):
        """Quando il danno è stato chiuso: «Riparato» segnato qui, o la richiesta in Manutenzione completata o rifiutata."""
        if self.chiuso_il:
            return self.chiuso_il
        i = self.intervento
        if i is not None and i.stato == Intervento.Stato.COMPLETATA:
            return i.completata_il or i.segnalata_il
        if i is not None and i.stato == Intervento.Stato.RIFIUTATA:
            return i.approvata_il or i.segnalata_il
        return None

    @property
    def aperto(self):
        return self.e_danno and self.chiuso_quando is None


class BozzaProgramma(models.Model):
    """Logistica step 7 (richiesta #79, alternativa A scelta da Giulia il 04/12/2026): dalle richieste della settimana
    l'app propone il programma. Ogni voce va confermata a mano, una per una; con «Non va» si scrive perché e l'app ricalcola."""
    lunedi = models.DateField()
    creata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    creata_il = models.DateTimeField(default=timezone.now)
    inviata_il = models.DateTimeField(null=True, blank=True)
    inviata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    esempio = models.BooleanField(default=False)

    class Meta:
        verbose_name = 'bozza del programma'
        verbose_name_plural = 'bozze del programma'
        ordering = ['-lunedi', '-creata_il']

    def __str__(self):
        return f'Bozza settimana {self.lunedi:%d/%m/%Y}'


class VoceBozza(models.Model):
    class Stato(models.TextChoices):
        DA_GUARDARE = 'DA', 'Da guardare'
        CONFERMATA = 'OK', 'Confermata'
        NON_VA = 'NO', 'Non va'
        RICALCOLATA = 'RIC', 'Ricalcolata'

    class Motivo(models.TextChoices):
        MEZZO = 'MEZZO', 'mezzo sbagliato'
        CHI = 'CHI', 'autista o vettore sbagliato'
        GIORNO = 'GIORNO', 'giorno sbagliato'
        ALTRO = 'ALTRO', 'altro'

    bozza = models.ForeignKey(BozzaProgramma, on_delete=models.CASCADE, related_name='voci')
    carico = models.ForeignKey(Carico, on_delete=models.CASCADE, related_name='voci_bozza')
    giorno = models.DateField()
    autista = models.ForeignKey(Dipendente, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    vettore = models.ForeignKey(Vettore, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    mezzo = models.ForeignKey(MezzoTrasporto, null=True, blank=True, on_delete=models.SET_NULL, related_name='+', help_text='trattore, autocarro o vasca')
    semirimorchio = models.ForeignKey(MezzoTrasporto, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    tipo_mezzo = models.CharField('mezzo di carico', max_length=10, choices=MEZZI_DI_CARICO, blank=True)
    regole = models.JSONField('perché questa scelta', default=list, help_text='[[testo, va bene]]')
    stato = models.CharField(max_length=3, choices=Stato.choices, default=Stato.DA_GUARDARE)
    motivo_tipo = models.CharField(max_length=6, choices=Motivo.choices, blank=True)
    motivo = models.CharField('perché non va', max_length=300, blank=True)
    esclusioni = models.JSONField(default=dict, help_text='cosa non riproporre dopo i «Non va»')
    sostituisce = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='ricalcoli')
    confermata_da = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    confermata_il = models.DateTimeField(null=True, blank=True)
    regola_salvata = models.BooleanField(default=False)
    servizio = models.ForeignKey(Servizio, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        verbose_name = 'voce della bozza'
        verbose_name_plural = 'voci della bozza'
        ordering = ['giorno', 'pk']

    def __str__(self):
        return f'{self.giorno:%d/%m} · {self.chi} · {self.carico.luogo}'

    @property
    def chi(self):
        if self.autista_id:
            return self.autista.nome_breve
        if self.vettore_id:
            return self.vettore.nome
        return 'nessuno libero'

    @property
    def mezzi(self):
        t = ' + '.join(m.targa for m in (self.mezzo, self.semirimorchio) if m)
        tipo = self.get_tipo_mezzo_display().lower() if self.tipo_mezzo else ''
        return ' · '.join(x for x in (t, tipo) if x) or 'mezzo del vettore'

    @property
    def da_guardare(self):
        return self.stato in (self.Stato.DA_GUARDARE, self.Stato.RICALCOLATA)

