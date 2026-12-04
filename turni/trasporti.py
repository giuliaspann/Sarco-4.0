"""Trasporti, step 1 del piano sul modello DOT (richiesta #58, Giulia 02/12/2026): anagrafiche e import.

- Autisti dipendenti: dal file turni (mansione «Autista» o turni nell'area Trasporti negli ultimi 90 giorni).
- Mezzi: dallo scadenziario della Logistica (fogli «ASSICURAZIONE MEZZI», «REVISIONE MEZZI», «TASSE»),
  salvato in .xlsx; le visite mediche degli autisti dal foglio «SCADENZE».
- Autisti esterni, mezzi, clienti e luoghi: dal modello Excel che compila il collega della logistica
  (fogli «Autisti esterni», «Mezzi», «Clienti», «Luoghi»). Le celle vuote restano «da definire».
"""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

import openpyxl
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .importa import pulisci, trova_dipendente
from .models import (AutistaEsterno, ClienteTrasporti, Dipendente, LuogoTrasporti, MezzoTrasporto, Postazione,
                     Scadenza, Servizio, Turno)

# Giulia, 01/12/2026: l'Iveco Cursor 430 è FH042MW; nello scadenziario compare anche come FH042MV (errore)
ALIAS_TARGHE = {'FH042MV': 'FH042MW'}
# portate dette da Giulia il 01/12/2026
PORTATE = {MezzoTrasporto.Tipo.CISTERNA: Decimal(30), MezzoTrasporto.Tipo.VASCA: Decimal(32)}
TARGA = re.compile(r'[A-Z]{2}\d{3}[A-Z]{2}|[A-Z]{1,2}\d{5,6}')


def url_servizio(s):
    """Le notifiche all'autista aprono la sua pagina sul servizio giusto (step 5, richiesta #62)."""
    return f'{reverse("turni:autista")}?s={s.pk}'


# ---------------------------------------------------------------- autisti

def autisti_dipendenti():
    """I dipendenti che guidano: mansione Autista o turni nell'area Trasporti negli ultimi 90 giorni."""
    da = timezone.localdate() - timedelta(days=90)
    con_turni = Turno.objects.filter(postazione=Postazione.AUTISTA, data__gte=da).values('dipendente')
    return (Dipendente.objects.filter(attivo=True)
            .filter(Q(mansione__contains='AUTISTA') | Q(pk__in=con_turni)).distinct().order_by('nome'))


def turni_settimana(dip, giorno=None):
    """I giorni di questa settimana in cui l'autista è nell'area Trasporti (dal file turni)."""
    giorno = giorno or timezone.localdate()
    lunedi = giorno - timedelta(days=giorno.weekday())
    giorni = (Turno.objects.filter(dipendente=dip, data__range=(lunedi, lunedi + timedelta(days=6)), postazione=Postazione.AUTISTA)
              .order_by('data').values_list('data', flat=True).distinct())
    nomi = ['Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab', 'Dom']
    return [nomi[g.weekday()] for g in giorni]


def in_turno_oggi(dip, giorno=None):
    giorno = giorno or timezone.localdate()
    return Turno.objects.filter(dipendente=dip, data=giorno, postazione=Postazione.AUTISTA).exists()


def idoneita(dip):
    """La visita medica (idoneità alla mansione) più recente registrata, o None."""
    return Scadenza.objects.filter(dipendente=dip, tipo=Scadenza.Tipo.VISITA, chiusa_il__isnull=True).order_by('-scade_il').first()


# ---------------------------------------------------------------- lettura celle

def _data(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = pulisci(v)
    for fmt in ('%d/%m/%Y', '%d/%m/%y', '%Y-%m-%d', '%d-%m-%Y', '%d.%m.%Y'):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _numero(v):
    if v in (None, ''):
        return None
    try:
        return Decimal(str(v).replace('€', '').replace(',', '.').strip())
    except InvalidOperation:
        return None


def targhe(testo):
    """Le targhe scritte in una cella: «XB225AF - (AB41899)» → [XB225AF, AB41899]; «FH042MV» → [FH042MW]."""
    trovate = TARGA.findall(pulisci(testo).upper().replace(' ', ''))
    return [ALIAS_TARGHE.get(t, t) for t in trovate]


def tipo_mezzo(*testi):
    """Il tipo dei mezzi dei trasporti dalla descrizione dello scadenziario; None per auto, furgoni, pale, carrelli."""
    s = ' '.join(pulisci(t).upper() for t in testi)
    primo = pulisci(testi[0]).upper() if testi else ''
    if primo == 'AUTO' or primo.startswith('AUTO ') or any(p in s for p in ('FURGONE', 'LAND ROVER', 'PALA', 'CARRELLO', 'SMART', 'BMW')):
        return None
    if 'CISTERN' in s or 'SILOS' in s:
        return MezzoTrasporto.Tipo.CISTERNA
    if 'VASCA' in s:
        return MezzoTrasporto.Tipo.VASCA
    if 'SEMIRIMORCHIO' in s:
        return MezzoTrasporto.Tipo.SEMIRIMORCHIO
    if 'RIMORCHIO' in s:
        return MezzoTrasporto.Tipo.RIMORCHIO
    if 'TRATTORE' in s:
        return MezzoTrasporto.Tipo.TRATTORE
    if 'AUTOCARRO' in s or 'MOTRICE' in s or 'AUTOMEZZO' in s:
        return MezzoTrasporto.Tipo.AUTOCARRO
    return None


def _righe_con_intestazione(ws, parola='targa'):
    """Le righe sotto l'intestazione che contiene «Targa», come dizionari {intestazione minuscola: valore};
    si ferma a «MEZZI NON TARGATI»."""
    righe = list(ws.iter_rows(values_only=True))
    for i, riga in enumerate(righe[:15]):
        intest = [pulisci(c).lower() for c in riga]
        if any(c == parola or c.startswith(parola + ' ') for c in intest):
            uscita = []
            for r in righe[i + 1:]:
                testo = ' '.join(pulisci(c) for c in r).upper()
                if 'NON TARGATI' in testo:
                    break
                if not testo.strip():
                    continue
                uscita.append({intest[j]: r[j] for j in range(min(len(intest), len(r))) if intest[j]})
            return uscita
    return []


def _campo(riga, *chiavi):
    for k, v in riga.items():
        if any(c in k for c in chiavi) and v not in (None, ''):
            return v
    return None


# ---------------------------------------------------------------- scadenziario della Logistica

@transaction.atomic
def importa_scadenziario(file):
    """Mezzi dei trasporti e visite mediche degli autisti dallo scadenziario (.xlsx). Restituisce un riepilogo."""
    wb = openpyxl.load_workbook(file, data_only=True)
    fogli = {pulisci(n).upper(): wb[n] for n in wb.sheetnames}
    if not any(n in fogli for n in ('ASSICURAZIONE MEZZI', 'REVISIONE MEZZI', 'TASSE')):
        raise ValueError('Nel file non trovo i fogli dello scadenziario («ASSICURAZIONE MEZZI», «REVISIONE MEZZI», «TASSE»).')

    alias = {}          # ogni targa letta → targa principale
    mezzi = {}          # targa principale → campi
    for nome_foglio in ('ASSICURAZIONE MEZZI', 'REVISIONE MEZZI', 'TASSE'):
        if nome_foglio not in fogli:
            continue
        for riga in _righe_con_intestazione(fogli[nome_foglio]):
            descr = pulisci(_campo(riga, 'tipo'))
            modello = pulisci(_campo(riga, 'modello'))
            tg = targhe(_campo(riga, 'targa') or '')
            tipo = tipo_mezzo(descr, modello)
            if not tg or tipo is None:
                continue
            principale = next((alias[t] for t in tg if t in alias), tg[0])
            for t in tg:
                alias[t] = principale
            m = mezzi.setdefault(principale, {'tipo': tipo, 'modello': '', 'altre': set(), 'venduto': False})
            m['altre'].update(t for t in tg if t != principale)
            if modello and not m['modello']:
                m['modello'] = modello
            if 'VENDIT' in ' '.join(pulisci(v).upper() for v in riga.values()):
                m['venduto'] = True
            if nome_foglio == 'ASSICURAZIONE MEZZI':
                m['assicurazione'] = _data(_campo(riga, 'quietanza')) or _data(_campo(riga, 'contratto'))
                m['compagnia'] = pulisci(_campo(riga, 'compagnia'))
                polizza = pulisci(_campo(riga, 'polizza'))
                m['polizza'] = polizza if any(ch.isdigit() for ch in polizza) else ''
            elif nome_foglio == 'REVISIONE MEZZI':
                m['revisione'] = _data(_campo(riga, 'scadenza'))
            else:
                m['tassa'] = _data(_campo(riga, 'scadenza'))

    nuovi = aggiornati = 0
    for targa, m in mezzi.items():
        obj, creato = MezzoTrasporto.objects.get_or_create(targa=targa, defaults={'tipo': m['tipo']})
        nuovi += creato
        aggiornati += not creato
        if creato or not obj.modello:
            obj.modello = m['modello'][:60]
        for campo in ('revisione', 'assicurazione', 'tassa'):
            if m.get(campo):
                setattr(obj, campo, m[campo])
        if m.get('compagnia'):
            obj.compagnia = m['compagnia'][:60]
        if m.get('polizza'):
            obj.polizza = m['polizza'][:40]
        if obj.portata_t is None and obj.tipo in PORTATE:
            obj.portata_t = PORTATE[obj.tipo]
        if m['altre'] and 'altre targhe' not in obj.note:
            obj.note = (obj.note + f' · altre targhe: {", ".join(sorted(m["altre"]))}').strip(' ·')[:300]
        if m['venduto']:
            obj.attivo = False
        obj.esempio = False
        obj.save()

    visite = 0
    if 'SCADENZE' in fogli:
        autisti = list(autisti_dipendenti())
        for riga in _righe_con_intestazione(fogli['SCADENZE'], 'tipologia'):
            if 'VISITA' not in pulisci(_campo(riga, 'tipologia')).upper():
                continue
            nome, quando = pulisci(_campo(riga, 'cognome')), _data(_campo(riga, 'data'))
            dip = trova_dipendente(nome, autisti) if nome and quando else None
            if dip is None:
                continue
            _, creata = Scadenza.objects.get_or_create(dipendente=dip, tipo=Scadenza.Tipo.VISITA, scade_il=quando,
                                                       defaults={'descrizione': 'idoneità alla mansione (scadenziario)'})
            visite += creata
    return {'mezzi_nuovi': nuovi, 'mezzi_aggiornati': aggiornati, 'visite': visite}


# ---------------------------------------------------------------- modello Excel per il collega della logistica

FOGLI_MODELLO = {
    'Autisti esterni': ['Nome', 'Ditta', 'Telefono', 'Email', 'Canale preferito', 'Targa abituale', 'Note'],
    'Mezzi': ['Targa', 'Tipo', 'Marca', 'Modello', 'Portata (t)', 'Cosa carica', 'Scadenza revisione', 'Scadenza assicurazione',
              'Compagnia', 'Numero polizza', 'Scadenza tassa', 'Codice GPS (Tracker One)', 'Note'],
    'Clienti': ['Nome', 'Tipo', 'Cosa trasportiamo', 'Codice rifiuto (EER)', 'Come si fattura', 'Tariffa (€)', 'Note'],
    'Luoghi': ['Nome', 'Tipo', 'Indirizzo', 'Latitudine', 'Longitudine', 'Zona di arrivo (m)', 'Orari', 'Referente', 'Note'],
}
SCELTE = {
    ('Autisti esterni', 'Canale preferito'): ['WhatsApp', 'Email'],
    ('Mezzi', 'Tipo'): [l for _, l in MezzoTrasporto.Tipo.choices],
    ('Clienti', 'Tipo'): [l for _, l in ClienteTrasporti.Tipo.choices],
    ('Clienti', 'Come si fattura'): [l for v, l in ClienteTrasporti.Fatturazione.choices if v],
    ('Luoghi', 'Tipo'): [l for _, l in LuogoTrasporti.Tipo.choices],
}


def _scelta(choices, testo):
    t = pulisci(testo).lower()
    for v, l in choices:
        if t and (t == l.lower() or t == v.lower() or l.lower().startswith(t)):
            return v
    return None


def _leggi_foglio(ws):
    righe = list(ws.iter_rows(values_only=True))
    if not righe:
        return []
    intest = [pulisci(c) for c in righe[0]]
    return [{intest[j]: r[j] for j in range(min(len(intest), len(r))) if intest[j]}
            for r in righe[1:] if any(pulisci(c) for c in r)]


@transaction.atomic
def importa_modello(file):
    """I fogli del modello Excel: aggiunge e aggiorna (non cancella). Restituisce il riepilogo e le righe saltate."""
    wb = openpyxl.load_workbook(file, data_only=True)
    if not any(f in wb.sheetnames for f in FOGLI_MODELLO):
        raise ValueError('Nel file non trovo i fogli del modello («Autisti esterni», «Mezzi», «Clienti», «Luoghi»).')
    conta, saltate = {}, []

    def testo(r, k, n=300):
        return pulisci(r.get(k))[:n]

    if 'Autisti esterni' in wb.sheetnames:
        for r in _leggi_foglio(wb['Autisti esterni']):
            if not testo(r, 'Nome'):
                continue
            obj, _ = AutistaEsterno.objects.get_or_create(nome=testo(r, 'Nome', 100), ditta=testo(r, 'Ditta', 100))
            obj.telefono, obj.targa_abituale, obj.note = testo(r, 'Telefono', 30), testo(r, 'Targa abituale', 20).upper(), testo(r, 'Note')
            obj.email = testo(r, 'Email', 254)
            obj.canale = 'EMAIL' if testo(r, 'Canale preferito').lower().startswith('e') else 'WHATSAPP'
            obj.esempio = False
            obj.save()
            conta['autisti esterni'] = conta.get('autisti esterni', 0) + 1
    if 'Mezzi' in wb.sheetnames:
        for r in _leggi_foglio(wb['Mezzi']):
            tg = targhe(r.get('Targa'))
            tipo = _scelta(MezzoTrasporto.Tipo.choices, r.get('Tipo'))
            if not tg:
                continue
            if tipo is None and not MezzoTrasporto.objects.filter(targa=tg[0]).exists():
                saltate.append(f'Mezzi · {tg[0]}: tipo mancante o non riconosciuto')
                continue
            obj, _ = MezzoTrasporto.objects.get_or_create(targa=tg[0], defaults={'tipo': tipo})
            if tipo:
                obj.tipo = tipo
            for campo, col, n in (('marca', 'Marca', 60), ('modello', 'Modello', 60), ('carica', 'Cosa carica', 120),
                                  ('compagnia', 'Compagnia', 60), ('polizza', 'Numero polizza', 40),
                                  ('codice_gps', 'Codice GPS (Tracker One)', 40), ('note', 'Note', 300)):
                if testo(r, col):
                    setattr(obj, campo, testo(r, col, n))
            for campo, col in (('revisione', 'Scadenza revisione'), ('assicurazione', 'Scadenza assicurazione'), ('tassa', 'Scadenza tassa')):
                if _data(r.get(col)):
                    setattr(obj, campo, _data(r.get(col)))
            if _numero(r.get('Portata (t)')) is not None:
                obj.portata_t = _numero(r.get('Portata (t)'))
            obj.esempio = False
            obj.save()
            conta['mezzi'] = conta.get('mezzi', 0) + 1
    if 'Clienti' in wb.sheetnames:
        for r in _leggi_foglio(wb['Clienti']):
            if not testo(r, 'Nome'):
                continue
            obj, _ = ClienteTrasporti.objects.get_or_create(nome=testo(r, 'Nome', 100))
            obj.tipo = _scelta(ClienteTrasporti.Tipo.choices, r.get('Tipo')) or obj.tipo
            fatt = _scelta([c for c in ClienteTrasporti.Fatturazione.choices if c[0]], r.get('Come si fattura'))
            if fatt:
                obj.fatturazione = fatt
            for campo, col, n in (('cosa', 'Cosa trasportiamo', 150), ('codice_rifiuto', 'Codice rifiuto (EER)', 20), ('note', 'Note', 300)):
                if testo(r, col):
                    setattr(obj, campo, testo(r, col, n))
            if _numero(r.get('Tariffa (€)')) is not None:
                obj.tariffa = _numero(r.get('Tariffa (€)'))
            obj.esempio = False
            obj.save()
            conta['clienti'] = conta.get('clienti', 0) + 1
    if 'Luoghi' in wb.sheetnames:
        for r in _leggi_foglio(wb['Luoghi']):
            if not testo(r, 'Nome'):
                continue
            obj, _ = LuogoTrasporti.objects.get_or_create(nome=testo(r, 'Nome', 100))
            obj.tipo = _scelta(LuogoTrasporti.Tipo.choices, r.get('Tipo')) or obj.tipo
            for campo, col, n in (('indirizzo', 'Indirizzo', 200), ('orari', 'Orari', 120), ('referente', 'Referente', 120), ('note', 'Note', 300)):
                if testo(r, col):
                    setattr(obj, campo, testo(r, col, n))
            for campo, col in (('latitudine', 'Latitudine'), ('longitudine', 'Longitudine')):
                if _numero(r.get(col)) is not None:
                    setattr(obj, campo, _numero(r.get(col)))
            if _numero(r.get('Zona di arrivo (m)')):
                obj.raggio_m = int(_numero(r.get('Zona di arrivo (m)')))
            obj.esempio = False
            obj.save()
            conta['luoghi'] = conta.get('luoghi', 0) + 1
    return conta, saltate


def importa_file(file):
    """Riconosce da sé se è lo scadenziario o il modello; restituisce il messaggio per la pagina."""
    nome = getattr(file, 'name', str(file)).lower()
    if nome.endswith('.xls'):
        raise ValueError('Il file è in formato .xls: aprilo con Excel e salvalo come .xlsx, poi caricalo di nuovo.')
    wb = openpyxl.load_workbook(file, read_only=True)
    fogli = {pulisci(n).upper() for n in wb.sheetnames}
    wb.close()
    if hasattr(file, 'seek'):
        file.seek(0)
    if fogli & {'ASSICURAZIONE MEZZI', 'REVISIONE MEZZI', 'TASSE'}:
        r = importa_scadenziario(file)
        return (f'Scadenziario caricato: {r["mezzi_nuovi"]} mezzi nuovi, {r["mezzi_aggiornati"]} aggiornati, '
                f'{r["visite"]} visite mediche degli autisti.'), []
    conta, saltate = importa_modello(file)
    fatto = ', '.join(f'{n} {k}' for k, n in conta.items()) or 'nessuna riga'
    return f'Modello caricato: {fatto}.', saltate


# ---------------------------------------------------------------- dati d'esempio (solo app di prova)

ESEMPI_CLIENTI = [
    ('Sarco', 'SARCO', 'Vetro in entrata e MPS in uscita', '', ''),
    ('O-I Marsala', 'TERZI', 'Soda, ritirata al porto di Palermo', '', 'VIAGGIO'),
    ('Cantine Fina', 'TERZI', 'Fanghi verso Sicilfert', '', 'TONNELLATA'),
    ('Liberty Lines', 'TERZI', 'Indifferenziato', '', ''),
    ('Assuli', 'TERZI', 'Fitofarmaci verso Exakta', '150110', ''),
]
ESEMPI_LUOGHI = [
    ('Sarco · Marsala', 'SEDE', 'Sede e piattaforma'),
    ('O-I · Marsala', 'DEST', 'Vetreria: scarico MPS e soda'),
    ('Porto di Palermo', 'PORTO', 'Imbarchi per Bari e Napoli'),
    ("Morgan's · Enna", 'CARICO', 'Piattaforma vetro (lotto CoReVe)'),
    ('Palermo Recuperi', 'CARICO', 'Piattaforma vetro (lotto CoReVe)'),
    ('Sicilfert', 'DEST', 'Destinazione fanghi'),
    ('Mulino Sarco', 'INTERNO', 'Navetta interna'),
]


def crea_esempi():
    """Clienti, luoghi e un autista esterno d'esempio, segnati «esempio», per vedere le pagine prima dei dati veri."""
    for nome, tipo, cosa, eer, fatt in ESEMPI_CLIENTI:
        ClienteTrasporti.objects.get_or_create(nome=nome, defaults={'tipo': tipo, 'cosa': cosa, 'codice_rifiuto': eer, 'fatturazione': fatt, 'esempio': True})
    for nome, tipo, note in ESEMPI_LUOGHI:
        LuogoTrasporti.objects.get_or_create(nome=nome, defaults={'tipo': tipo, 'note': note, 'esempio': True})
    AutistaEsterno.objects.get_or_create(nome='Autista di prova', ditta='Trasporti di prova srl', defaults={'esempio': True})


def genera_modello():
    """Il file Excel da dare al collega della logistica: un foglio per anagrafica, con le colonne giuste, le scelte
    a tendina e, già scritto, quello che l'app sa adesso (mezzi dallo scadenziario, clienti e luoghi conosciuti)."""
    from io import BytesIO

    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.Workbook()
    istr = wb.active
    istr.title = 'Come si compila'
    righe = [
        'Trasporti · dati da compilare per Sarco Workspace',
        '',
        'Un foglio per ogni anagrafica: Autisti esterni, Mezzi, Clienti, Luoghi.',
        'Una riga per ogni autista, mezzo, cliente o luogo. Le celle che non sai lasciale vuote.',
        'Dove c\'è la freccia nella cella scegli dalla tendina (tipo, come si fattura).',
        'Le date scrivile come 15/01/2027.',
        'Le righe già scritte vengono dall\'app (scadenziario della Logistica): correggile o completale.',
        'Gli autisti dipendenti non servono: l\'app li prende dal file turni.',
        'Quando hai finito, mandalo a Giulia: si carica da Trasporti › Importa da Excel.',
    ]
    for i, t in enumerate(righe, 1):
        istr.cell(i, 1, t).font = Font(bold=(i == 1), size=14 if i == 1 else 11)
    istr.column_dimensions['A'].width = 100

    intest = Font(bold=True, color='FFFFFF')
    sfondo = PatternFill('solid', fgColor='00384F')
    esistenti = {
        'Autisti esterni': [[a.nome, a.ditta, a.telefono, a.email, a.get_canale_display(), a.targa_abituale, a.note] for a in AutistaEsterno.objects.filter(esempio=False)],
        'Mezzi': [[m.targa, m.get_tipo_display(), m.marca, m.modello, float(m.portata_t) if m.portata_t is not None else None, m.carica,
                   m.revisione, m.assicurazione, m.compagnia, m.polizza, m.tassa, m.codice_gps, m.note]
                  for m in MezzoTrasporto.objects.filter(attivo=True).order_by('tipo', 'targa')],
        'Clienti': [[c.nome, c.get_tipo_display(), c.cosa, c.codice_rifiuto, c.get_fatturazione_display() if c.fatturazione else None,
                     float(c.tariffa) if c.tariffa is not None else None, c.note] for c in ClienteTrasporti.objects.all()],
        'Luoghi': [[l.nome, l.get_tipo_display(), l.indirizzo, float(l.latitudine) if l.latitudine is not None else None,
                    float(l.longitudine) if l.longitudine is not None else None, l.raggio_m, l.orari, l.referente, l.note]
                   for l in LuogoTrasporti.objects.all()],
    }
    for nome, colonne in FOGLI_MODELLO.items():
        ws = wb.create_sheet(nome)
        ws.append(colonne)
        for j, c in enumerate(colonne, 1):
            cella = ws.cell(1, j)
            cella.font, cella.fill = intest, sfondo
            cella.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            ws.column_dimensions[cella.column_letter].width = max(14, len(c) + 4)
        for riga in esistenti[nome]:
            ws.append(riga)
        for j, c in enumerate(colonne, 1):
            if (nome, c) in SCELTE:
                lettera = ws.cell(1, j).column_letter
                dv = DataValidation(type='list', formula1='"' + ','.join(SCELTE[(nome, c)]) + '"', allow_blank=True)
                ws.add_data_validation(dv)
                dv.add(f'{lettera}2:{lettera}500')
            if c.startswith('Scadenza'):
                for r in range(2, 501):
                    ws.cell(r, j).number_format = 'DD/MM/YYYY'
        ws.freeze_panes = 'A2'
    uscita = BytesIO()
    wb.save(uscita)
    return uscita.getvalue()


# ---------------------------------------------------------------- pianificazione (step 2, richiesta #59)

GIORNI = ['lunedì', 'martedì', 'mercoledì', 'giovedì', 'venerdì', 'sabato', 'domenica']
MESI = ['', 'gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio', 'agosto', 'settembre', 'ottobre', 'novembre', 'dicembre']


def nome_giorno(g):
    return f'{GIORNI[g.weekday()]} {g.day}/{g.month}'


def blocchi_mezzo(mezzo, giorno):
    """Le scadenze già passate nel giorno del servizio: con queste il servizio non si può inviare."""
    if mezzo is None:
        return []
    blocchi = [f'{n} scaduta il {d:%d/%m/%Y}' for n, d in (('revisione', mezzo.revisione), ('assicurazione', mezzo.assicurazione), ('tassa', mezzo.tassa))
               if d and d < giorno]
    # Logistica step 6 (#78): un danno «non utilizzabile» ancora aperto ferma il mezzo finché non è riparato
    from .logistica import fermo
    danno = fermo(mezzo)
    if danno is not None:
        blocchi.append(f'non utilizzabile: {danno.descrizione or "danno"} del {timezone.localtime(danno.quando):%d/%m}')
    return blocchi


def problemi_invio(s):
    """Cosa manca per poter inviare il servizio all'autista."""
    problemi = []
    if not (s.autista_id or s.autista_esterno_id):
        problemi.append("manca l'autista")
    if s.autista_id and s.autista_esterno_id:
        problemi.append('scegli un solo autista, interno o esterno')
    if not (s.carico_id and s.scarico_id):
        problemi.append('mancano carico o scarico')
    for m in (s.mezzo, s.semirimorchio):
        problemi += [f'{m.targa}: {b}' for b in blocchi_mezzo(m, s.data)]
    return problemi


def _riga(s):
    ora = f'{s.ora_carico:%H:%M} ' if s.ora_carico else ''
    cosa = f' · {s.cosa}' if s.cosa else ''
    t = f' {format(Decimal(str(s.quantita_t)).normalize(), "f").replace(".", ",")} t' if s.quantita_t is not None else ''  # 28,0 → «28 t»
    righe = [f'{ora}carico · {s.carico or "da definire"}{cosa}{t}']
    righe.append(f'{s.ora_scarico:%H:%M} ' if s.ora_scarico else '')
    righe[-1] += f'scarico · {s.scarico or "da definire"}'
    return righe


def messaggio(servizi, chi):
    """Il programma di un giorno in forma schematica, da copiare in WhatsApp o in un'email (autisti esterni)."""
    servizi = list(servizi)
    giorno = servizi[0].data
    righe = [f'Sarco · programma di {nome_giorno(giorno)}', f'Per: {chi}', '']
    n = 1
    for s in servizi:
        for r in _riga(s):
            righe.append(f'{n}) {r}')
            n += 1
        targa = s.mezzi if (s.mezzo_id or s.semirimorchio_id) else (s.autista_esterno.targa_abituale if s.autista_esterno and s.autista_esterno.targa_abituale else 'vostro')
        righe.append(f'   Mezzo: {targa} · Rif. {s.numero}')
        if s.note:
            righe.append(f'   Nota: {s.note}')
    righe += ['', 'Per conferma rispondere OK.']
    return '\n'.join(righe)


def link_whatsapp(telefono, testo):
    from urllib.parse import quote

    numero = ''.join(ch for ch in telefono if ch.isdigit())
    if numero and not numero.startswith('39') and len(numero) <= 10:
        numero = '39' + numero
    return f'https://wa.me/{numero}?text={quote(testo)}' if numero else f'https://wa.me/?text={quote(testo)}'


def link_email(email, oggetto, testo):
    from urllib.parse import quote

    return f'mailto:{email}?subject={quote(oggetto)}&body={quote(testo)}'


def invia_interni(giorno, chi):
    """Manda nell'app il programma del giorno agli autisti interni (una notifica per autista).
    Restituisce (autisti avvisati, servizi inviati, servizi saltati con il motivo)."""
    from . import push

    da_inviare = Servizio.objects.filter(data=giorno, autista__isnull=False, inviato_il__isnull=True).exclude(
        stato=Servizio.Stato.ANNULLATO).select_related('autista', 'mezzo', 'semirimorchio', 'carico', 'scarico')
    per_autista, saltati = {}, []
    for s in da_inviare:
        p = problemi_invio(s)
        if p:
            saltati.append(f'{s.numero}: {"; ".join(p)}')
        elif not s.autista.utente_id:
            saltati.append(f'{s.numero}: {s.autista.nome_breve} non ha ancora l\'accesso all\'app')
        else:
            per_autista.setdefault(s.autista, []).append(s)
    adesso = timezone.now()
    for autista, servizi in per_autista.items():
        for s in servizi:
            s.inviato_il, s.inviato_con = adesso, 'APP'
            s.save(update_fields=['inviato_il', 'inviato_con'])
        n = len(servizi)
        push.invia({autista.utente_id}, f'Programma di {nome_giorno(giorno)}', f'{n} {"servizio" if n == 1 else "servizi"}: ' + ' · '.join(s.tratta for s in servizi)[:250],
                   reverse('turni:autista'), mittente=chi)
    return len(per_autista), sum(len(v) for v in per_autista.values()), saltati


# ---------------------------------------------------------------- Dettaglio servizio e Intervieni (step 4, richiesta #61)

MINUTI_RITARDO = [(15, '15 min'), (30, '30 min'), (60, '1 ora'), (120, '2 ore')]
MOTIVI_RITARDO = ['Traffico', 'Attesa al carico', 'Guasto', 'Nave in ritardo', 'Altro']


def _quantita(s):
    return f'{format(Decimal(str(s.quantita_t)).normalize(), "f").replace(".", ",")} t' if s.quantita_t is not None else ''


def _durata(minuti):
    if minuti < 60:
        return f'{minuti} minuti'
    ore, resto = divmod(minuti, 60)
    testo = '1 ora' if ore == 1 else f'{ore} ore'
    return f'{testo} e {resto} minuti' if resto else testo


def cronologia(s):
    """Le tappe del servizio in ordine di ora: quelle successe (dagli eventi) e quelle ancora da fare (dagli orari).
    Ogni tappa: {'stato': fatto / problema / ritardo / prossima, 'ora', 'titolo', 'sotto'}."""
    from .models import EventoServizio

    eventi = list(s.eventi.select_related('autore').all())
    tipi = {e.tipo for e in eventi}
    concluso = s.stato == Servizio.Stato.CONCLUSO or EventoServizio.Tipo.CONCLUSO in tipi
    tappe = []
    for e in eventi:
        ora = timezone.localtime(e.quando)
        stato = {'PROBLEMA': 'problema', 'RITARDO': 'ritardo'}.get(e.tipo, 'fatto')
        chi = ''
        if e.autore_id:
            dip = getattr(e.autore, 'dipendente', None)
            chi = dip.nome_breve if dip else (e.autore.get_full_name() or e.autore.username)
        tappe.append({'stato': stato, 'ora': ora.strftime('%H:%M'), 'ordine': ora.time(), 'titolo': e.testo,
                      'sotto': ' · '.join(x for x in (e.get_tipo_display() if e.tipo in ('MESSAGGIO', 'DOCUMENTO', 'NOTA') else '', f'da {chi}' if chi else '') if x)})
    if not concluso:
        if s.ora_carico and not tipi & {'ARRIVO', 'CARICO', 'SCARICO'} and not s.posizioni.exists():  # con il GPS il mezzo è già partito
            tappe.append({'stato': 'prossima', 'ora': f'{s.ora_carico:%H:%M}', 'ordine': s.ora_carico,
                          'titolo': f'Posizionamento a {s.carico or "carico da definire"}', 'sotto': 'previsto'})
        if 'SCARICO' not in tipi:
            ora = s.scarico_stimato or s.ora_scarico
            sotto = 'previsto'
            if s.ora_scarico and s.ritardo_min:
                sotto = f'previsto {s.ora_scarico:%H:%M} · stima ora {s.scarico_stimato:%H:%M}'
            tappe.append({'stato': 'prossima', 'ora': f'{ora:%H:%M}' if ora else '--:--', 'ordine': ora or datetime.max.time(),
                          'titolo': f'Scarico a {s.scarico or "da definire"}', 'sotto': sotto})
    return sorted(tappe, key=lambda t: t['ordine'])


def responsabili_logistica():
    from django.contrib.auth import get_user_model

    return set(get_user_model().objects.filter(is_active=True, dipendente__resp_logistica=True).values_list('pk', flat=True))


def messaggio_ritardo(s, minuti, motivo):
    righe = [f'Sarco Trasporti · {s.numero} del {s.data:%d/%m}', f'{s.tratta}' + (f', {_quantita(s)}' if s.quantita_t is not None else ''),
             f'Ritardo di circa {_durata(minuti)}' + (f' ({motivo.lower()}).' if motivo else '.')]
    if s.ora_scarico:
        righe.append(f'Arrivo previsto allo scarico: {s.scarico_stimato:%H:%M} invece di {s.ora_scarico:%H:%M}.')
    return '\n'.join(righe)


def segnala_ritardo(s, minuti, motivo, avvisa, chi):
    """Il servizio passa a «In ritardo», la nuova ora va nella cronologia e partono gli avvisi scelti.
    avvisa: insieme di 'cliente', 'logistica', 'autista'. Restituisce (evento, [chi è stato avvisato], [avvertenze])."""
    from . import push
    from .models import EventoServizio

    s.ritardo_min = minuti
    s.stato = Servizio.Stato.IN_RITARDO
    s.save(update_fields=['ritardo_min', 'stato'])
    testo = messaggio_ritardo(s, minuti, motivo)
    avvisati, avvertenze = [], []
    url = f'/turni/pc/trasporti/dashboard/?s={s.pk}'
    if 'logistica' in avvisa:
        ids = responsabili_logistica() - {getattr(chi, 'pk', None)}
        if ids:
            push.invia(ids, f'{s.numero} in ritardo', testo.replace('\n', ' · ')[:250], url, mittente=chi)
            avvisati.append('responsabile logistica')
        elif not responsabili_logistica():
            avvertenze.append('nessun responsabile logistica indicato: si segna nell\'anagrafica dei dipendenti')
    if 'autista' in avvisa:
        if s.autista_id and s.autista.utente_id:
            push.invia({s.autista.utente_id}, f'{s.numero}: nuova ora di scarico', testo.replace('\n', ' · ')[:250], url_servizio(s), mittente=chi)
            avvisati.append(s.autista.nome_breve)
        elif s.autista_esterno_id:
            avvertenze.append(f'{s.autista_esterno} non ha l\'app: il messaggio è pronto da mandare')
        elif s.autista_id:
            avvertenze.append(f'{s.autista.nome_breve} non ha ancora l\'accesso all\'app')
    cliente = 'cliente' in avvisa and s.cliente_id
    if cliente:
        avvisati.append(f'{s.cliente} (messaggio pronto da mandare)')
    dettagli = f' ({motivo.lower()})' if motivo else ''
    stima = f' · scarico stimato {s.scarico_stimato:%H:%M}' if s.ora_scarico else ''
    evento = EventoServizio.objects.create(
        servizio=s, tipo=EventoServizio.Tipo.RITARDO, autore=chi, testo=f'Ritardo di circa {_durata(minuti)}{dettagli}{stima}'[:300],
        messaggio=testo if (cliente or (s.autista_esterno_id and 'autista' in avvisa)) else '')
    return evento, avvisati, avvertenze


def scrivi_autista(s, testo, chi):
    """Agli interni arriva nell'app; per gli esterni il messaggio resta pronto da mandare su WhatsApp o per email."""
    from . import push
    from .models import EventoServizio

    if s.autista_id and s.autista.utente_id:
        push.invia({s.autista.utente_id}, f'{s.numero} · messaggio dall\'ufficio', testo[:250], url_servizio(s), mittente=chi)
        EventoServizio.objects.create(servizio=s, tipo=EventoServizio.Tipo.MESSAGGIO, autore=chi, testo=f'Scritto a {s.autista.nome_breve}: «{testo}»'[:300])
        return f'Messaggio mandato a {s.autista.nome_breve} nell\'app.'
    if s.autista_esterno_id:
        EventoServizio.objects.create(servizio=s, tipo=EventoServizio.Tipo.MESSAGGIO, autore=chi, testo=f'Per {s.autista_esterno}: «{testo}»'[:300],
                                      messaggio=f'Sarco Trasporti · {s.numero} del {s.data:%d/%m}\n{testo}')
        return f'Messaggio pronto per {s.autista_esterno}: lo trovi qui sotto da copiare.'
    return None


def segna_concluso(s, chi):
    from .models import EventoServizio

    s.stato = Servizio.Stato.CONCLUSO
    s.save(update_fields=['stato'])
    EventoServizio.objects.create(servizio=s, tipo=EventoServizio.Tipo.CONCLUSO, autore=chi, testo=f'Servizio concluso · scaricato a {s.scarico or "destinazione"}'[:300])


# ---------------------------------------------------------------- Servizi del mese e pre-fatture (step 8, richiesta #65)
# Giulia 03/12/2026: niente sezione a parte, un riquadro nella scheda Servizi con il riepilogo per cliente e l'Excel.

def servizi_del_mese(primo, cliente=None):
    """I servizi non annullati del mese che inizia da `primo`, con documenti già caricati."""
    import calendar

    ultimo = primo.replace(day=calendar.monthrange(primo.year, primo.month)[1])
    # conta il mese in cui arriva a destino (spedito il 30/11, arrivato l'1/12 = dicembre); senza data di arrivo, la data del servizio
    qs = (Servizio.objects.filter(Q(arrivato_il__range=(primo, ultimo)) | Q(arrivato_il__isnull=True, data__range=(primo, ultimo)))
          .exclude(stato=Servizio.Stato.ANNULLATO)
          .select_related('cliente', 'carico', 'scarico', 'mezzo', 'semirimorchio', 'autista', 'autista_esterno')
          .prefetch_related('documenti').order_by('data', 'ora_carico', 'pk'))
    if cliente is not None:
        qs = qs.filter(cliente=cliente)
    return list(qs)


def ha_fir(s):
    """Il FIR c'è se è scritto il numero (RENTRI) o se è stato caricato il file."""
    return bool(s.numero_fir) or any(d.tipo == 'FIR' for d in s.documenti.all())


def importo_stimato(cliente, viaggi, tonnellate):
    """L'importo dalla tariffa del cliente, o None se non si può calcolare (tariffa o modo di fatturare mancanti, a km)."""
    if cliente is None or cliente.tariffa is None:
        return None
    f = cliente.fatturazione
    if f == ClienteTrasporti.Fatturazione.VIAGGIO:
        return (cliente.tariffa * viaggi).quantize(Decimal('0.01'))
    if f == ClienteTrasporti.Fatturazione.TONNELLATA:
        return (cliente.tariffa * tonnellate).quantize(Decimal('0.01'))
    if f == ClienteTrasporti.Fatturazione.FISSO:
        return cliente.tariffa
    return None


def prefatture(servizi):
    """Una riga per cliente conto terzi: viaggi, tonnellate, importo stimato e cosa manca prima di fatturare."""
    gruppi = {}
    for s in servizi:
        if s.cliente and s.cliente.tipo == ClienteTrasporti.Tipo.TERZI:
            gruppi.setdefault(s.cliente, []).append(s)
    righe = []
    for c, lista in sorted(gruppi.items(), key=lambda x: x[0].nome.lower()):
        t = sum((s.tonnellate_fattura or Decimal('0')) for s in lista)  # il peso accettato a destino, se c'è
        mancano = []
        senza_fir = sum(1 for s in lista if not ha_fir(s))
        aperti = sum(1 for s in lista if s.stato != Servizio.Stato.CONCLUSO)
        senza_t = sum(1 for s in lista if s.tonnellate_fattura is None)
        peso_partenza = sum(1 for s in lista if s.peso_destino_t is None and s.quantita_t is not None)
        if senza_fir:
            mancano.append(f'{senza_fir} senza FIR')
        if aperti:
            mancano.append(f'{aperti} non conclus{"o" if aperti == 1 else "i"}')
        if senza_t and c.fatturazione == ClienteTrasporti.Fatturazione.TONNELLATA:
            mancano.append(f'{senza_t} senza tonnellate')
        if peso_partenza and c.fatturazione == ClienteTrasporti.Fatturazione.TONNELLATA:
            mancano.append(f'{peso_partenza} con il peso di partenza')
        importo = importo_stimato(c, len(lista), t)
        if importo is None:
            mancano.append('tariffa da completare' if c.fatturazione != ClienteTrasporti.Fatturazione.KM else 'a km: calcolo a mano')
        righe.append({'cliente': c, 'viaggi': len(lista), 'tonnellate': t, 'come': c.get_fatturazione_display(),
                      'tariffa': c.tariffa, 'importo': importo, 'mancano': mancano})
    return righe


def excel_servizi(primo, servizi, righe):
    """Il file Excel del mese: foglio «Pre-fatture» (una riga per cliente) e foglio «Servizi» (una riga per viaggio)."""
    import io

    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    mese = f'{MESI[primo.month]} {primo.year}'

    def testata(ws, titolo, intest, larghezze):
        ws.append([titolo])
        ws['A1'].font = Font(bold=True, size=13)
        ws.append(intest)
        for c in ws[2]:
            c.font = Font(bold=True, color='FFFFFF')
            c.fill = PatternFill('solid', fgColor='1F3864')
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        for i, w in enumerate(larghezze, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = 'A3'

    ws = wb.active
    ws.title = 'Pre-fatture'
    testata(ws, f'Pre-fatture conto terzi · {mese}', ['Cliente', 'Viaggi', 'Tonnellate', 'Come si fattura', 'Tariffa (€)',
                                                    'Importo stimato (€)', 'Da controllare'], [32, 9, 12, 18, 12, 18, 44])
    for r in righe:
        ws.append([r['cliente'].nome, r['viaggi'], float(r['tonnellate']), r['come'],
                   float(r['tariffa']) if r['tariffa'] is not None else None,
                   float(r['importo']) if r['importo'] is not None else None, ', '.join(r['mancano'])])
    for riga in ws.iter_rows(min_row=3):
        riga[2].number_format = '#,##0.0'
        riga[4].number_format = riga[5].number_format = '#,##0.00'

    ws2 = wb.create_sheet('Servizi')
    testata(ws2, f'Servizi di {mese}', ['Data', 'Numero', 'Cliente', 'Carico', 'Scarico', 'Cosa', 'Tonnellate', 'Mezzi', 'Autista',
                                      'Stato', 'FIR', 'Arrivato il', 'Peso a destino'], [11, 9, 28, 24, 24, 22, 11, 22, 22, 13, 18, 12, 13])
    for s in servizi:
        ws2.append([s.data.strftime('%d/%m/%Y'), s.numero, s.cliente.nome if s.cliente else '', str(s.carico or ''), str(s.scarico or ''),
                    s.cosa, float(s.quantita_t) if s.quantita_t is not None else None, s.mezzi, s.chi_guida, s.get_stato_display(),
                    s.numero_fir or ('file caricato' if ha_fir(s) else 'manca'), s.arrivato_il.strftime('%d/%m/%Y') if s.arrivato_il else '',
                    float(s.peso_destino_t) if s.peso_destino_t is not None else None])
    if ws2.max_row >= 3:
        ws2.auto_filter.ref = f'A2:M{ws2.max_row}'
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
