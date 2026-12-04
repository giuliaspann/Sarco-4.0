"""Logistica: le basi per pianificare (step 1, richiesta #73; riunione con il responsabile logistica del 03/12/2026).

- La settimana di ogni luogo: aperto, chiuso, fermo (lavori, manutenzioni) o con limiti, dagli avvisi con le date.
- Il mezzo giusto per un prodotto in un sito: l'eccezione del sito vince, poi il preferito del prodotto, poi quello del luogo.
- Le omologhe delle discariche: quanto è già stato conferito e quanto manca alla scadenza.
"""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from .models import MEZZI_DI_CARICO, Carico, EventoCarico, ImpostazioniLogistica, LuogoTrasporti, NotaLuogo, Servizio, Vettore

NOMI_GIORNI = ['Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab', 'Dom']
NOME_MEZZO = dict(MEZZI_DI_CARICO)
AVVISO_OMOLOGA_GIORNI = 30


def lunedi_di(giorno):
    return giorno - timedelta(days=giorno.weekday())


def avvisi(luogo, da, a):
    """Le note con date che toccano il periodo da-a (comprese)."""
    return [n for n in luogo.note_pianificazione.all()
            if n.dal is not None and n.dal <= a and (n.al or n.dal) >= da]


def giorno_del_luogo(luogo, giorno, note=None):
    """{'data', 'stato': aperto/chiuso/fermo/limitato, 'testo', 'nota'} per quel giorno."""
    note = avvisi(luogo, giorno, giorno) if note is None else [n for n in note if n.dal <= giorno <= (n.al or n.dal)]
    for effetto, stato in ((NotaLuogo.Effetto.FERMO, 'fermo'), (NotaLuogo.Effetto.LIMITATO, 'limitato')):
        n = next((n for n in note if n.effetto == effetto), None)
        if n:
            return {'data': giorno, 'stato': stato, 'testo': 'fermo' if stato == 'fermo' else 'limiti', 'nota': n.testo}
    if luogo.giorni_apertura and str(giorno.weekday()) not in luogo.giorni_apertura:
        return {'data': giorno, 'stato': 'chiuso', 'testo': 'chiuso', 'nota': ''}
    nota = next((n.testo for n in note), '')
    return {'data': giorno, 'stato': 'aperto', 'testo': 'aperto', 'nota': nota}


def settimana(luogo, lunedi):
    note = avvisi(luogo, lunedi, lunedi + timedelta(days=6))
    giorni = []
    for i in range(7):
        g = giorno_del_luogo(luogo, lunedi + timedelta(days=i), note)
        g['nome'] = f'{NOMI_GIORNI[i]} {g["data"].day}'
        giorni.append(g)
    return giorni


def mezzi_del_luogo(luogo):
    """[(codice, nome, ammesso, preferito)] per i chip della scheda."""
    ammessi = luogo.ammessi()
    return [(k, n, not ammessi or k in ammessi, k == luogo.mezzo_preferito) for k, n in MEZZI_DI_CARICO]


def mezzo_per(prodotto, luogo=None):
    """Il mezzo da usare per quel prodotto in quel sito, e perché. None se non c'è una regola."""
    if prodotto is None:
        return None
    if luogo is not None:
        ecc = prodotto.eccezioni.filter(luogo=luogo).first()
        if ecc:
            return ecc.mezzo, f'eccezione di {luogo}' + (f': {ecc.nota}' if ecc.nota else '')
    candidati = prodotto.ammessi() or [k for k, _ in MEZZI_DI_CARICO]
    if luogo is not None and luogo.ammessi():
        candidati = [m for m in candidati if m in luogo.ammessi()]
    if prodotto.mezzo_preferito and prodotto.mezzo_preferito in candidati:
        return prodotto.mezzo_preferito, 'preferito per il prodotto'
    if luogo is not None and luogo.mezzo_preferito and luogo.mezzo_preferito in candidati:
        return luogo.mezzo_preferito, f'preferito per {luogo}'
    if len(candidati) == 1:
        return candidati[0], 'unico mezzo possibile'
    return None


def stato_omologa(o, oggi=None):
    """{'conferite', 'restano', 'percento', 'giorni', 'avviso'}: le tonnellate contano i servizi conclusi verso la discarica."""
    oggi = oggi or timezone.localdate()
    qs = Servizio.objects.filter(scarico=o.luogo, stato=Servizio.Stato.CONCLUSO, data__lte=o.scadenza)
    if o.rilasciata_il:
        qs = qs.filter(data__gte=o.rilasciata_il)
    conferite = qs.aggregate(t=Sum('quantita_t'))['t'] or Decimal('0')
    restano = (o.quantita_t - conferite) if o.quantita_t is not None else None
    percento = int(min(100, conferite * 100 / o.quantita_t)) if o.quantita_t else 0
    giorni = (o.scadenza - oggi).days
    avviso = None
    if giorni < 0:
        avviso = (f'Omologa scaduta il {o.scadenza:%d/%m/%Y}: non si può conferire', 'rosso')
    elif giorni <= AVVISO_OMOLOGA_GIORNI:
        avviso = (f'Omologa in scadenza tra {giorni} giorni: rinnovarla entro il {o.scadenza:%d/%m/%Y}', 'arancio')
    elif restano is not None and o.quantita_t and restano <= o.quantita_t / 10:
        avviso = (f'Restano solo {restano:g} t autorizzate', 'arancio')
    return {'conferite': conferite, 'restano': restano, 'percento': percento, 'barra': int(round(percento / 5) * 5), 'giorni': giorni, 'avviso': avviso}


def luoghi_con_avvisi(lunedi):
    """Gli id dei luoghi con un avviso (fermo o limiti) nella settimana."""
    fine = lunedi + timedelta(days=6)
    return set(NotaLuogo.objects.filter(dal__isnull=False, dal__lte=fine).filter(Q(al__gte=lunedi) | Q(al__isnull=True, dal__gte=lunedi))
               .exclude(effetto=NotaLuogo.Effetto.NOTA).values_list('luogo_id', flat=True))



# ---------------------------------------------------------------- Carichi della settimana (step 2, richiesta #74)

def tonnellate(c):
    """Le tonnellate di un carico: quelle arrivate se ci sono, se no le previste, se no il peso medio del prodotto."""
    for t in (c.peso_arrivato_t, c.quantita_t, c.prodotto.peso_medio_t if c.prodotto_id else None):
        if t is not None:
            return t
    return Decimal('0')


def carichi_settimana(verso, lunedi):
    fine = lunedi + timedelta(days=6)
    return (Carico.objects.filter(verso=verso, giorno__range=(lunedi, fine)).exclude(stato=Carico.Stato.ANNULLATO)
            .select_related('luogo', 'prodotto', 'vettore', 'autista', 'cliente').prefetch_related('luogo__note_pianificazione'))


def andamento(carichi, oggi):
    """In linea, indietro o avanti: i carichi arrivati a destino rispetto a quelli previsti fino a oggi."""
    previsti = sum(1 for c in carichi if c.giorno <= oggi)
    fatti = sum(1 for c in carichi if c.stato == Carico.Stato.ARRIVATO)
    d = fatti - previsti
    if not previsti and not fatti:
        return {'testo': '—', 'tono': '', 'scarto': 0}
    if d == 0:
        return {'testo': 'in linea', 'tono': 'verde', 'scarto': 0}
    return {'testo': f'{"indietro" if d < 0 else "avanti"} di {abs(d)}', 'tono': 'rosso' if d < 0 else 'blu', 'scarto': d}


def griglia(verso, lunedi, oggi=None):
    """La griglia della settimana: una riga per luogo, una colonna per giorno (sabato e domenica solo se c'è un carico).

    {'giorni': [...], 'righe': [{'luogo', 'prodotti', 'nota', 'celle': [{'giorno', 'stato', 'nota', 'carichi', 'attenzione'}], 'quanti'}],
     'tonnellate': [per giorno], 'totale_t', 'numeri': {'richiesti', 'affidati', 'da_affidare', 'arrivati'}}"""
    oggi = oggi or timezone.localdate()
    carichi = list(carichi_settimana(verso, lunedi))
    arrivi = previsione(lunedi) if verso == Carico.Verso.ENTRATA else None
    n_giorni = 7 if any(c.giorno.weekday() >= 5 for c in carichi) or (arrivi and any(arrivi['per_giorno'][5:])) else 5
    giorni = [lunedi + timedelta(days=i) for i in range(n_giorni)]
    per_luogo = {}
    for c in carichi:
        per_luogo.setdefault(c.luogo, []).append(c)
    righe = []
    for luogo in sorted(per_luogo, key=lambda l: l.nome.lower()):
        suoi = per_luogo[luogo]
        sett = settimana(luogo, lunedi)
        celle = []
        for g in giorni:
            info = sett[g.weekday()]
            qui = [c for c in suoi if c.giorno == g]
            celle.append({'giorno': g, 'stato': info['stato'], 'testo': info['testo'], 'nota': info['nota'], 'carichi': qui,
                          'attenzione': bool(qui) and info['stato'] in ('fermo', 'chiuso')})
        fissa = next((n.testo for n in luogo.note_pianificazione.all() if n.dal is None), '')
        avviso = next((g['nota'] for g in sett if g['stato'] in ('fermo', 'limitato') and g['nota']), '')
        prodotti = sorted({c.prodotto.nome for c in suoi if c.prodotto_id})
        righe.append({'luogo': luogo, 'prodotti': ', '.join(prodotti), 'nota': avviso or fissa, 'celle': celle, 'quanti': len(suoi),
                      'andamento': andamento(suoi, oggi)})
    ton = [sum((tonnellate(c) for c in carichi if c.giorno == g), Decimal('0')) for g in giorni]
    stati = [c.stato for c in carichi]
    if arrivi:
        arrivi['celle'] = arrivi['celle'][:n_giorni]
    return {
        'giorni': giorni, 'righe': righe, 'tonnellate': ton, 'totale_t': sum(ton, Decimal('0')), 'arrivi': arrivi,
        'numeri': {'richiesti': len(carichi), 'affidati': len(carichi) - stati.count(Carico.Stato.RICHIESTO),
                   'da_affidare': stati.count(Carico.Stato.RICHIESTO), 'arrivati': stati.count(Carico.Stato.ARRIVATO),
                   'senza_conferma': sum(1 for c in carichi if c.stato == Carico.Stato.PARTITO and c.partito_il and c.partito_il < oggi),
                   'indietro': sum(1 for r in righe if r['andamento']['scarto'] < 0)},
        'consegne': [(sum(1 for c in carichi if c.giorno == g and c.stato == Carico.Stato.ARRIVATO), sum(1 for c in carichi if c.giorno == g))
                     for g in giorni],
    }



# ---------------------------------------------------------------- Quanto arriva in piazzale (step 3, richiesta #75)
# Alternativa B scelta da Giulia il 04/12/2026: due righe in più nella griglia dei carichi e l'avviso in alto.

NOMI_LUNGHI = ['lunedì', 'martedì', 'mercoledì', 'giovedì', 'venerdì', 'sabato', 'domenica']


def arrivo(c):
    """Il giorno in cui il carico arriva da noi: quello rinviato, o il giorno dopo per chi «carica oggi e scarica domani»."""
    if c.arrivo_previsto:
        return c.arrivo_previsto
    if c.verso == Carico.Verso.ENTRATA and c.vettore_id and c.vettore.scarico == Vettore.Scarico.GIORNO_DOPO:
        return c.giorno + timedelta(days=1)
    return c.giorno


def giorno_lavorativo_dopo(g):
    g += timedelta(days=1)
    while g.weekday() >= 5:
        g += timedelta(days=1)
    return g


def previsione(lunedi, imp=None):
    """Le tonnellate che arrivano in piazzale ogni giorno della settimana (lun-dom): carichi in entrata per giorno di arrivo
    più le consegne dirette stimate (lun-ven). {'per_giorno', 'celle', 'pieni', 'soglia', 'dirette', 'totale'}"""
    imp = imp or ImpostazioniLogistica.attuali()
    fine = lunedi + timedelta(days=6)
    carichi = (Carico.objects.filter(verso=Carico.Verso.ENTRATA, giorno__range=(lunedi - timedelta(days=7), fine))
               .exclude(stato=Carico.Stato.ANNULLATO).select_related('vettore', 'prodotto'))
    per_giorno = [Decimal('0')] * 7
    for c in carichi:
        a = arrivo(c)
        if lunedi <= a <= fine:
            per_giorno[(a - lunedi).days] += tonnellate(c)
    for i in range(5):
        per_giorno[i] += imp.dirette_t
    soglia = Decimal(imp.soglia_t)
    celle = []
    for i, t in enumerate(per_giorno):
        tono = 'rosso' if soglia and t > soglia else ('arancio' if soglia and t > soglia * Decimal('0.85') else ('verde' if t else ''))
        celle.append({'giorno': lunedi + timedelta(days=i), 't': t, 'tono': tono, 'oltre': t - soglia if soglia and t > soglia else 0})
    return {'per_giorno': per_giorno, 'celle': celle, 'pieni': [c for c in celle if c['tono'] == 'rosso'],
            'soglia': imp.soglia_t, 'dirette': imp.dirette_t, 'totale': sum(per_giorno, Decimal('0'))}


def chi_puo_aspettare(giorno):
    """I vettori che possono tenere il carico un giorno in più, con i loro carichi affidati che arrivano quel giorno
    e il messaggio pronto da mandare. Chi scarica in giornata o non può aspettare non compare."""
    dopo = giorno_lavorativo_dopo(giorno)
    carichi = (Carico.objects.filter(verso=Carico.Verso.ENTRATA, stato=Carico.Stato.AFFIDATO, vettore__puo_trattenere=True,
                                     giorno__range=(giorno - timedelta(days=7), giorno), arrivo_previsto__isnull=True)  # chi ha già aspettato una volta no
               .select_related('vettore', 'luogo', 'prodotto'))
    per_vettore = {}
    for c in carichi:
        if arrivo(c) == giorno:
            per_vettore.setdefault(c.vettore, []).append(c)
    voci = []
    for v, suoi in sorted(per_vettore.items(), key=lambda x: x[0].nome):
        luoghi = sorted({c.luogo.nome.split(' · ')[-1] for c in suoi})
        n = len(suoi)
        testo = (f'Buongiorno, {NOMI_LUNGHI[giorno.weekday()]} {giorno.day} il nostro piazzale è pieno: '
                 f'potete scaricare {NOMI_LUNGHI[dopo.weekday()]} {dopo.day} '
                 f'{"i " + str(n) + " carichi" if n > 1 else "il carico"} di {" e ".join(luoghi)} invece di {NOMI_LUNGHI[giorno.weekday()]} {giorno.day}? Grazie, Sarco')
        voci.append({'vettore': v, 'carichi': suoi, 'quanti': n, 't': sum((tonnellate(c) for c in suoi), Decimal('0')), 'messaggio': testo})
    return {'giorno': giorno, 'dopo': dopo, 'voci': voci}


def rinvia(vettore, giorno, chi=None):
    """Il vettore ha detto sì: i suoi carichi che arrivavano quel giorno scaricano il giorno lavorativo dopo."""
    dopo = giorno_lavorativo_dopo(giorno)
    spostati = []
    for c in (Carico.objects.filter(verso=Carico.Verso.ENTRATA, stato=Carico.Stato.AFFIDATO, vettore=vettore,
                                    giorno__range=(giorno - timedelta(days=7), giorno)).select_related('vettore')):
        if arrivo(c) == giorno:
            c.arrivo_previsto = dopo
            c.save(update_fields=['arrivo_previsto'])
            segna(c, f'Scarica {nome_giorno(dopo)} invece di {nome_giorno(giorno)}: piazzale pieno', chi)
            spostati.append(c)
    return spostati, dopo


def nome_giorno(g):
    return f'{NOMI_GIORNI[g.weekday()]} {g.day}'


def segna(carico, testo, chi=None):
    EventoCarico.objects.create(carico=carico, testo=testo[:300], autore=chi)


def richiedi(verso, luogo, giorno, quanti=1, prodotto=None, quantita_t=None, cliente=None, note='', chi=None, esempio=False):
    """Crea i carichi richiesti (es. «3 carichi giovedì da Licata») e scrive la prima riga della cronologia."""
    nuovi = []
    for _ in range(max(1, min(int(quanti or 1), 20))):
        c = Carico.objects.create(verso=verso, luogo=luogo, giorno=giorno, prodotto=prodotto, quantita_t=quantita_t,
                                  cliente=cliente, note=note, creato_da=chi, esempio=esempio)
        segna(c, f'Richiesto per {nome_giorno(giorno)}' + (f' · {prodotto}' if prodotto else ''), chi)
        nuovi.append(c)
    return nuovi


def affida(carico, vettore=None, autista=None, chi=None):
    carico.vettore, carico.autista = vettore, (None if vettore else autista)
    if carico.stato == Carico.Stato.RICHIESTO:
        carico.stato = Carico.Stato.AFFIDATO
    carico.save(update_fields=['vettore', 'autista', 'stato'])
    segna(carico, f'Affidato a {carico.affidato_a}', chi)


def togli_affidamento(carico, chi=None):
    prima = carico.affidato_a
    carico.vettore = carico.autista = None
    carico.stato = Carico.Stato.RICHIESTO
    carico.save(update_fields=['vettore', 'autista', 'stato'])
    segna(carico, f'Tolto a {prima}: torna da affidare', chi)


def sposta(carico, giorno, chi=None):
    if giorno == carico.giorno:
        return
    prima = carico.giorno
    carico.giorno = giorno
    carico.save(update_fields=['giorno'])
    segna(carico, f'Spostato da {nome_giorno(prima)} a {nome_giorno(giorno)}', chi)


def partito(carico, numero_ddt, il=None, peso=None, chi=None):
    """Il camion è uscito: l'accettazione scrive il numero del DDT (step 4), così il DDT scaricato del vettore si ritrova."""
    carico.stato = Carico.Stato.PARTITO
    carico.numero_ddt, carico.partito_il, carico.peso_partenza_t = numero_ddt, il or timezone.localdate(), peso
    carico.save(update_fields=['stato', 'numero_ddt', 'partito_il', 'peso_partenza_t'])
    segna(carico, f'Partito · DDT {numero_ddt}' + (f' · {peso:g} t caricate' if peso is not None else ''), chi)


def arrivato(carico, numero_ddt='', peso=None, chi=None, il=None):
    carico.stato = Carico.Stato.ARRIVATO
    carico.numero_ddt = numero_ddt or carico.numero_ddt
    carico.peso_arrivato_t = peso
    carico.arrivato_il = il or timezone.localdate()
    carico.save(update_fields=['stato', 'numero_ddt', 'peso_arrivato_t', 'arrivato_il'])
    segna(carico, f'{carico.nome_stato}' + (f' · DDT {carico.numero_ddt}' if carico.numero_ddt else '') + (f' · {peso:g} t' if peso is not None else '')
          + (f' · accettato il {il:%d/%m}' if il and il != timezone.localdate() else ''), chi)


def sollecito(carico):
    """Il messaggio per il vettore quando il DDT è partito ma non è arrivata la conferma di scarico."""
    quando = f' (partito {NOMI_LUNGHI[carico.partito_il.weekday()]} {carico.partito_il.day})' if carico.partito_il else ''
    return (f'Buongiorno, per {carico.luogo} ci manca la conferma di scarico del DDT {carico.numero_ddt}{quando}. '
            f'Ci mandate data e peso a destino? Grazie, Sarco')


# ---------------------------------------------------------------- DDT scaricati comunicati dal vettore (step 4)

def _ddt(x):
    x = ''.join(x.split()).upper().lstrip('N.').lstrip('°')
    return x.lstrip('0') or x


def leggi_ddt(testo, oggi=None):
    """Le righe della lista del vettore: «0458 Ottaviano 09/12 29,1» → numero, luogo, data, peso (luogo, data e peso facoltativi)."""
    import re
    from datetime import date
    from decimal import InvalidOperation
    oggi = oggi or timezone.localdate()
    righe = []
    for riga in (testo or '').splitlines():
        parole = riga.replace(';', ' ').replace('\t', ' ').split()
        if not parole or not any(ch.isdigit() for ch in parole[0]):
            continue
        numero, resto, il, peso, luogo = parole[0].strip('.,'), parole[1:], None, None, []
        for w in resto:
            m = re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?', w)
            if m and il is None:
                g, me, a = int(m[1]), int(m[2]), m[3]
                anno = (2000 + int(a) if len(a) == 2 else int(a)) if a else oggi.year
                try:
                    il = date(anno, me, g)
                except ValueError:
                    continue
                if not a and il > oggi + timedelta(days=7):
                    il = il.replace(year=anno - 1)
                continue
            n = w.lower().rstrip('t').replace(',', '.')
            if re.fullmatch(r'\d+(\.\d+)?', n) and peso is None:
                try:
                    peso = Decimal(n)
                except InvalidOperation:
                    pass
                continue
            if w.lower() not in ('t', 'ton', 'kg', '-', '·'):
                luogo.append(w)
        righe.append({'riga': riga.strip(), 'numero': numero, 'luogo': ' '.join(luogo), 'il': il, 'peso': peso})
    return righe


def _stesso_luogo(testo, luogo):
    parole = [w.lower() for w in testo.replace('·', ' ').split() if len(w) >= 3]
    nome = luogo.nome.lower()
    return not parole or any(w in nome for w in parole)


def controlla_ddt(righe, vettore=None):
    """Per ogni riga: il carico con quel DDT e l'esito (ok, manca il peso, sito diverso, già registrato, non trovato)."""
    candidati = (Carico.objects.exclude(numero_ddt='').exclude(stato=Carico.Stato.ANNULLATO)
                 .select_related('luogo', 'vettore', 'prodotto').order_by('-giorno'))
    per_numero = {}
    for c in candidati:
        per_numero.setdefault(_ddt(c.numero_ddt), c)
    for r in righe:
        c = per_numero.get(_ddt(r['numero']))
        r['carico'] = c
        if c is None:
            r['esito'], r['tono'], r['nota'] = 'non_trovato', 'rosso', 'Nessun carico partito con questo DDT: scrivilo prima nel carico («Partito»)'
        elif c.stato == Carico.Stato.ARRIVATO:
            r['esito'], r['tono'], r['nota'] = 'gia', 'grigio', 'Già registrato' + (f' il {c.arrivato_il:%d/%m}' if c.arrivato_il else '')
        elif not _stesso_luogo(r['luogo'], c.luogo):
            r['esito'], r['tono'], r['nota'] = 'sito', 'rosso', f'Nel programma il DDT {c.numero_ddt} va a {c.luogo}: controlla'
        elif r['peso'] is None:
            r['esito'], r['tono'], r['nota'] = 'ok', 'arancio', 'Torna · manca il peso, si aggiunge dopo'
        else:
            r['esito'], r['tono'], r['nota'] = 'ok', 'verde', 'Torna'
        if c is not None and vettore is not None and c.vettore_id and c.vettore_id != vettore.pk and r['esito'] == 'ok':
            r['nota'] += f' · era affidato a {c.vettore}'
    return righe


def registra_ddt(righe, chi=None):
    fatti = []
    for r in righe:
        if r.get('esito') == 'ok':
            arrivato(r['carico'], r['carico'].numero_ddt, r['peso'], chi, il=r['il'])
            fatti.append(r['carico'])
    return fatti


def annulla(carico, motivo='', chi=None):
    carico.stato = Carico.Stato.ANNULLATO
    carico.save(update_fields=['stato'])
    segna(carico, 'Annullato' + (f': {motivo}' if motivo else ''), chi)


__all__ = ['LuogoTrasporti', 'settimana', 'mezzo_per', 'stato_omologa', 'luoghi_con_avvisi', 'lunedi_di', 'mezzi_del_luogo', 'griglia', 'richiedi', 'affida', 'sposta', 'arrivato', 'annulla']


# ---------------------------------------------------------------- Semirimorchi Sarco (step 5, richiesta #77)
# Dove sono, se sono carichi o vuoti, cosa portano e per chi: si ricava dai tasti dell'autista (o dalle righe dell'ufficio).
# Nei porti conta la sosta gratuita del luogo (ore dal rilascio); un semirimorchio carico e fermo da più di 3 giorni va guardato.

FERMO_CARICO_GIORNI = 3
NOME_STATO_SR = {'VIAGGIO': 'In viaggio', 'CARICO': 'Carico', 'VUOTO': 'Vuoto', 'NUOVO': 'Nessun movimento'}
TONO_STATO_SR = {'VIAGGIO': 'blu', 'CARICO': 'verde', 'VUOTO': 'grigio', 'NUOVO': 'grigio'}


def semirimorchi():
    from .models import MezzoTrasporto
    return MezzoTrasporto.objects.filter(tipo=MezzoTrasporto.Tipo.SEMIRIMORCHIO, attivo=True).order_by('targa')


def _movimenti(m):
    return list(m.movimenti.select_related('luogo', 'destinazione', 'prodotto', 'autista').order_by('quando', 'pk'))


def _applica(st, mv):
    from .models import MovimentoSemirimorchio as Mv
    a = mv.azione
    if a == Mv.Azione.PRESO:
        st.update(agganciato=True, da=mv.quando, autista=mv.autista or st['autista'])
        return
    st.update(luogo=mv.luogo, dove=mv.dove or st['dove'], da=mv.quando, autista=mv.autista or st['autista'])
    if a == Mv.Azione.CARICATO:
        st.update(agganciato=True, pieno=True, prodotto=mv.prodotto, quantita_t=mv.quantita_t, destinazione=mv.destinazione,
                  numero_ddt=mv.numero_ddt, caricato_il=mv.quando)
    elif a == Mv.Azione.SCARICATO:
        st.update(agganciato=True, pieno=False, prodotto=None, quantita_t=None, destinazione=None, numero_ddt='', caricato_il=None)
    elif a == Mv.Azione.LASCIATO:
        st['agganciato'] = False


def _vuoto_stato(m):
    return {'mezzo': m, 'mossi': False, 'agganciato': False, 'pieno': False, 'luogo': None, 'dove': '', 'da': None, 'autista': None,
            'prodotto': None, 'quantita_t': None, 'destinazione': None, 'numero_ddt': '', 'caricato_il': None}


def _fine_sosta(st):
    ore = st['luogo'].sosta_gratuita_ore if st['luogo'] is not None else None
    if st['agganciato'] or not ore or st['da'] is None:
        return None
    return st['da'] + timedelta(hours=ore)


def _quando(dt, ora):
    d, oggi = timezone.localtime(dt), timezone.localtime(ora).date()
    giorno = 'oggi' if d.date() == oggi else 'domani' if d.date() == oggi + timedelta(days=1) else f'{NOMI_LUNGHI[d.weekday()]} {d.day}/{d.month:02d}'
    return f'{giorno} alle {d:%H:%M}'


def stato_semirimorchio(m, movimenti=None, ora=None):
    """Lo stato adesso: {'stato': VIAGGIO/CARICO/VUOTO/NUOVO, 'nome', 'tono', 'dove', 'da', 'cosa', 'per_chi', 'sosta', 'avvisi': [(testo, tono)]}."""
    ora = ora or timezone.now()
    movimenti = _movimenti(m) if movimenti is None else movimenti
    st = _vuoto_stato(m)
    for mv in movimenti:
        if mv.quando > ora:
            break
        _applica(st, mv)
        st['mossi'] = True
    codice = 'NUOVO' if not st['mossi'] else 'VIAGGIO' if st['agganciato'] else 'CARICO' if st['pieno'] else 'VUOTO'
    chi = st['autista'].nome.split()[-1].title() if st['autista'] else ''
    dove = (f'Agganciato da {chi}' if chi else 'Agganciato a un trattore') if st['agganciato'] else (st['dove'] or '—')
    cosa = ''
    if st['pieno']:
        cosa = ' · '.join(x for x in (st['prodotto'].nome if st['prodotto'] else 'carico',
                                      (f"{st['quantita_t']:.1f}".rstrip('0').rstrip('.').replace('.', ',') + ' t') if st['quantita_t'] is not None else '',
                                      f"DDT {st['numero_ddt']}" if st['numero_ddt'] else '') if x)
    fine = _fine_sosta(st)
    avvisi, sosta = [], ''
    if fine is not None:
        if fine <= ora:
            sosta = f'a pagamento da {_quando(fine, ora)}'
            avvisi.append((f"{st['dove']}: la sosta gratuita di {m.targa} è finita {_quando(fine, ora)}, ora si paga.", 'rosso'))
        else:
            sosta = f'gratuita fino a {_quando(fine, ora)}'
            if timezone.localtime(fine).date() <= timezone.localtime(ora).date() + timedelta(days=1):
                avvisi.append((f"{st['dove']}: la sosta gratuita di {m.targa} scade {_quando(fine, ora)}. Va ritirato o si paga la sosta.", 'arancio'))
    fermo = (ora - st['da']).days if st['da'] is not None and not st['agganciato'] else 0
    if st['pieno'] and not st['agganciato'] and fermo > FERMO_CARICO_GIORNI - 1 and fine is None:
        avvisi.append((f"{m.targa} è carico e fermo a {st['dove']} da {fermo} giorni"
                       + (f" ({st['prodotto'].nome.lower()} per {st['destinazione']})" if st['prodotto'] and st['destinazione'] else '') + '.', 'rosso'))
    return {'mezzo': m, 'stato': codice, 'nome': NOME_STATO_SR[codice], 'tono': TONO_STATO_SR[codice], 'dove': dove, 'da': st['da'],
            'cosa': cosa or ('vuoto' if st['mossi'] else ''), 'per_chi': str(st['destinazione'] or ('disponibile' if codice == 'VUOTO' else '')),
            'sosta': sosta, 'fine_sosta': fine, 'avvisi': avvisi, 'pieno': st['pieno'], 'agganciato': st['agganciato']}


MEZZE_GIORNATE = 2  # la griglia nel tempo ha due caselle al giorno (mattina e pomeriggio)


def _tipo_intervallo(st, t0, t1):
    """I pezzi di un intervallo con lo stesso stato: [(da, a, tipo, testo)] (tipo: viaggio, vuoto, carico, gratis, paga)."""
    if not st['mossi']:
        return []
    if st['agganciato']:
        dest = f" → {st['destinazione'].nome.split('·')[-1].strip()}" if st['pieno'] and st['destinazione'] else ''
        return [(t0, t1, 'viaggio', ('in viaggio, carico' if st['pieno'] else 'in viaggio, vuoto') + dest)]
    dove = (st['dove'] or '').replace('Porto di ', 'Porto ')
    fine = _fine_sosta(st)
    if fine is not None:
        pezzi = [(t0, min(t1, fine), 'gratis', f"{dove} · {'carico' if st['pieno'] else 'vuoto'} · gratis")] if t0 < fine else []
        if fine < t1:
            pezzi.append((max(t0, fine), t1, 'paga', 'a pagamento'))
        return pezzi
    if st['pieno']:
        limite = st['da'] + timedelta(days=FERMO_CARICO_GIORNI)
        pezzi = [(t0, min(t1, limite), 'carico', f'{dove} · carico')] if t0 < limite else []
        if limite < t1:
            pezzi.append((max(t0, limite), t1, 'paga', f'carico e fermo da più di {FERMO_CARICO_GIORNI} giorni'))
        return pezzi
    return [(t0, t1, 'vuoto', f'{dove} · vuoto')]


def _con_fermi(pezzi, fermi, ora, inizio, fine):
    """Toglie dai pezzi i periodi in cui il mezzo è «non utilizzabile» e ci mette il pezzo rosso (step 6)."""
    if not fermi:
        return pezzi
    out = []
    for pz in pezzi:
        parti = [(pz['da'], pz['a'])]
        for f0, f1 in fermi:
            nuove = []
            for a, b in parti:
                if f1 <= a or f0 >= b:
                    nuove.append((a, b))
                    continue
                if a < f0:
                    nuove.append((a, f0))
                if f1 < b:
                    nuove.append((f1, b))
            parti = nuove
        out += [dict(pz, da=a, a=b) for a, b in parti]
    for f0, f1 in fermi:
        f0, f1 = max(f0, inizio), min(f1, fine)
        for a, b, futuro in ((f0, min(f1, ora), False), (max(f0, ora), f1, True)):
            if a < b:
                out.append({'da': a, 'a': b, 'tipo': 'rotto', 'testo': 'non utilizzabile', 'futuro': futuro})
    return sorted(out, key=lambda pz: pz['da'])


SEGNO_EVENTO = {'IN_ORDINE': ('ok', '✓'), 'DANNO': ('danno', '!'), 'INCIDENTE': ('danno', '!'), 'RIPARATO': ('riparato', '🔧')}
PESO_SEGNO = {'danno': 3, 'riparato': 2, 'ok': 1}


def nel_tempo(lunedi, giorni=9, ora=None):
    """La griglia dei mezzi da lunedì per `giorni` giorni: una riga per semirimorchio (e per gli altri mezzi con prese in consegna
    o danni) con i pezzi colorati, i bollini delle segnalazioni (step 6) e la riga di adesso."""
    from datetime import datetime as dt
    ora = ora or timezone.now()
    inizio = timezone.make_aware(dt.combine(lunedi, dt.min.time()))
    fine = inizio + timedelta(days=giorni)
    caselle = giorni * MEZZE_GIORNATE
    passo = timedelta(hours=24 // MEZZE_GIORNATE)

    def casella(t):
        return (t - inizio) / passo

    from .models import EventoMezzo, MezzoTrasporto
    righe = []
    altri = (MezzoTrasporto.objects.filter(attivo=True).exclude(tipo=MezzoTrasporto.Tipo.SEMIRIMORCHIO)
             .filter(Q(eventi_mezzo__quando__range=(inizio, fine)) | Q(eventi_mezzo__tipo__in=['DANNO', 'INCIDENTE'], eventi_mezzo__utilizzabile=False,
                                                                     eventi_mezzo__quando__lt=fine))
             .distinct().order_by('tipo', 'targa'))
    for m in list(semirimorchi()) + [x for x in altri if fermo(x, inizio) or x.eventi_mezzo.filter(quando__range=(inizio, fine)).exists()]:
        movimenti = _movimenti(m) if m.tipo == MezzoTrasporto.Tipo.SEMIRIMORCHIO else []
        st, cambi = _vuoto_stato(m), []
        for mv in movimenti:
            if mv.quando < inizio:
                _applica(st, mv)
                st['mossi'] = True
            elif mv.quando < fine:
                cambi.append(mv)
        pezzi, t0 = [], inizio
        for mv in cambi + [None]:
            t1 = mv.quando if mv else fine
            # quello che verrà dopo adesso è una previsione: si vede più chiaro
            for a, b, futuro in ((t0, min(t1, ora), False), (max(t0, ora), t1, True)):
                if a < b:
                    for x, y, tipo, testo in _tipo_intervallo(st, a, b):
                        pezzi.append({'da': x, 'a': y, 'tipo': tipo, 'testo': testo, 'futuro': futuro})
            if mv:
                _applica(st, mv)
                st['mossi'] = True
                t0 = mv.quando
        eventi = list(m.eventi_mezzo.select_related('intervento', 'autista').filter(quando__lt=fine))
        fermi = [(e.quando, e.chiuso_quando or fine) for e in eventi if e.e_danno and e.utilizzabile is False
                 and (e.chiuso_quando or fine) > inizio]
        pezzi = _con_fermi(pezzi, fermi, ora, inizio, fine)
        celle, fine_prec = [], 0
        for i, pz in enumerate(pezzi):
            a, b = max(int(casella(pz['da'])), fine_prec), min(caselle, -int(-casella(pz['a']) // 1))
            if b <= a:
                continue
            uguale = celle and celle[-1]['tipo'] == pz['tipo'] and celle[-1]['fine'] == a
            if uguale and not pz['futuro']:
                celle[-1]['fine'] = fine_prec = b
                continue
            celle.append({'inizio': a, 'fine': b, 'tipo': pz['tipo'], 'futuro': pz['futuro'],
                          'testo': '' if uguale else pz['testo']})
            fine_prec = b
        for c in celle:
            c['col'], c['span'] = c['inizio'] + 1, c['fine'] - c['inizio']
            c['mostra'] = c['testo'] if c['span'] >= 2 else ('➜' if c['tipo'] == 'viaggio' and c['testo'] else '')  # mezza giornata: solo il segno
        per_casella = {}
        for e in eventi:
            if e.quando >= inizio:
                per_casella.setdefault(min(caselle - 1, int(casella(e.quando))), []).append(e)
        bolli = []
        for k, evs in sorted(per_casella.items()):
            e = max(evs, key=lambda x: (PESO_SEGNO[SEGNO_EVENTO[x.tipo][0]], x.quando))
            bolli.append({'col': k + 1, 'tipo': SEGNO_EVENTO[e.tipo][0], 'segno': SEGNO_EVENTO[e.tipo][1], 'evento': e,
                          'titolo': ' · '.join(f'{x.get_tipo_display()} {timezone.localtime(x.quando):%d/%m %H:%M}' for x in evs)})
        righe.append({'mezzo': m, 'stato': stato_semirimorchio(m, movimenti, ora), 'celle': celle, 'bolli': bolli,
                      'semirimorchio': m.tipo == MezzoTrasporto.Tipo.SEMIRIMORCHIO})
    adesso = casella(ora)
    oggi = timezone.localtime(ora).date()
    giorni_l = [lunedi + timedelta(days=i) for i in range(giorni)]
    return {'righe': righe, 'giorni': [{'giorno': g, 'nome': f'{NOMI_GIORNI[g.weekday()]} {g.day}', 'oggi': g == oggi,
                                        'col': i * MEZZE_GIORNATE + 1} for i, g in enumerate(giorni_l)],
            'adesso': {'col': int(adesso) + 1, 'dopo': adesso % 1 >= .5} if 0 <= adesso < caselle else None,
            'avvisi': [(a, r['mezzo']) for r in righe for a in r['stato']['avvisi']]}


def registra_movimento(semirimorchio, azione, quando=None, luogo=None, luogo_testo='', prodotto=None, quantita_t=None, destinazione=None,
                       numero_ddt='', foto_ddt=None, autista=None, dall_app=False, note='', chi=None, esempio=False):
    """Un tasto dell'autista o una riga dell'ufficio. Prendendo un semirimorchio carico, cosa c'è dentro e dove va restano quelli dell'ultimo carico."""
    from .models import MovimentoSemirimorchio
    mv = MovimentoSemirimorchio(semirimorchio=semirimorchio, azione=azione, quando=quando or timezone.now(), luogo=luogo,
                                luogo_testo=luogo_testo, prodotto=prodotto, quantita_t=quantita_t, destinazione=destinazione,
                                numero_ddt=numero_ddt, autista=autista, dall_app=dall_app, note=note, autore=chi, esempio=esempio)
    if foto_ddt:
        mv.foto_ddt = foto_ddt
    mv.save()
    return mv


# ---------------------------------------------------------------- Presa in consegna e danni (step 6, richiesta #78)

def fermo(mezzo, quando=None):
    """Il danno «non utilizzabile» ancora aperto (o aperto in quel momento), se c'è: con questo il mezzo non si pianifica."""
    quando = quando or timezone.now()
    for e in mezzo.eventi_mezzo.filter(tipo__in=['DANNO', 'INCIDENTE'], utilizzabile=False, quando__lte=quando).select_related('intervento'):
        chiuso = e.chiuso_quando
        if chiuso is None or chiuso > quando:
            return e
    return None


def danni_aperti(mezzo=None):
    from .models import EventoMezzo
    qs = EventoMezzo.objects.filter(tipo__in=['DANNO', 'INCIDENTE'], chiuso_il__isnull=True).select_related('mezzo', 'intervento', 'autista', 'luogo')
    if mezzo is not None:
        qs = qs.filter(mezzo=mezzo)
    return [e for e in qs.order_by('-quando') if e.aperto]


def _nome(d):
    return d.nome.split()[-1].title() if d else ''


def testo_danno(e):
    chi = _nome(e.autista) or 'L\'ufficio'
    return (f'{e.mezzo.targa}: {chi} ha segnalato «{e.descrizione or e.get_tipo_display().lower()}»' + (f' a {e.dove}' if e.dove else '')
            + (' · non utilizzabile' if e.utilizzabile is False else ' · lo usa lo stesso'))


def dove_successo(danno):
    """Dall'ultimo «in ordine» al danno: dove è stato lasciato il semirimorchio. Se è uno solo, il danno è successo lì."""
    from .models import EventoMezzo, MovimentoSemirimorchio
    prima = (danno.mezzo.eventi_mezzo.filter(tipo=EventoMezzo.Tipo.IN_ORDINE, quando__lt=danno.quando).select_related('autista')
             .order_by('-quando').first())
    if prima is None:
        return {'prima': None, 'luoghi': [], 'testo': 'Nessun «in ordine» prima del danno: non si sa da quando c\'è.'}
    luoghi = []
    for mv in danno.mezzo.movimenti.filter(azione=MovimentoSemirimorchio.Azione.LASCIATO, quando__gte=prima.quando, quando__lt=danno.quando).select_related('luogo'):
        if mv.dove and mv.dove not in luoghi:
            luoghi.append(mv.dove)
    quando = f'{NOMI_LUNGHI[timezone.localtime(prima.quando).weekday()][:3]} {timezone.localtime(prima.quando):%d/%m}'
    chi = _nome(prima.autista) or 'ufficio'
    if len(luoghi) == 1:
        testo = f'Tra il ✓ ({chi}, {quando}) e il danno è stato lasciato solo a {luoghi[0]}: il danno è successo lì.'
    elif luoghi:
        testo = f'Tra il ✓ ({chi}, {quando}) e il danno è stato lasciato a: {", ".join(luoghi)}.'
    else:
        testo = f'Ultimo «in ordine»: {chi}, {quando}. Da allora non è stato lasciato da nessuna parte.'
    return {'prima': prima, 'luoghi': luoghi, 'testo': testo}


def registra_evento_mezzo(mezzo, tipo, quando=None, descrizione='', utilizzabile=None, luogo=None, luogo_testo='', foto=None, foto2=None,
                          autista=None, dall_app=False, chi=None, latitudine=None, longitudine=None, esempio=False):
    """«In ordine», danno o incidente (dall'app dell'autista o dall'ufficio). Un danno apre la richiesta in Manutenzione
    se il mezzo è collegato a una macchina: «Non utilizzabile» = macchina ferma, priorità alta."""
    from .models import EventoMezzo, Intervento
    e = EventoMezzo(mezzo=mezzo, tipo=tipo, quando=quando or timezone.now(), descrizione=descrizione,
                    utilizzabile=utilizzabile if tipo in ('DANNO', 'INCIDENTE') else None, luogo=luogo, luogo_testo=luogo_testo,
                    autista=autista, dall_app=dall_app, autore=chi, latitudine=latitudine, longitudine=longitudine, esempio=esempio)
    if foto:
        e.foto = foto
    if foto2:
        e.foto2 = foto2
    e.save()
    if e.e_danno and mezzo.macchina_id:
        i = Intervento.objects.create(
            macchina=mezzo.macchina, tipo=Intervento.Tipo.GUASTO, macchina_ferma=utilizzabile is False,
            priorita=Intervento.Priorita.ALTA if utilizzabile is False else Intervento.Priorita.NORMALE, segnalata_da=chi,
            descrizione=f'{mezzo.targa} · {e.get_tipo_display()}: {descrizione or "da vedere"}' + (f' ({e.dove})' if e.dove else '')
                        + (f' · segnalato da {_nome(autista)}' if autista else '') + (' · non utilizzabile' if utilizzabile is False else ''))
        if e.foto:
            i.foto_guasto.name = e.foto.name  # la stessa foto, senza copiarla
            i.save(update_fields=['foto_guasto'])
        e.intervento = i
        e.save(update_fields=['intervento'])
    return e


def segna_riparato(danno, chi=None, quando=None):
    from .models import EventoMezzo
    quando = quando or timezone.now()
    danno.chiuso_il = quando
    danno.save(update_fields=['chiuso_il'])
    return EventoMezzo.objects.create(mezzo=danno.mezzo, tipo=EventoMezzo.Tipo.RIPARATO, quando=quando, danno=danno, autore=chi,
                                      descrizione=danno.descrizione, esempio=danno.esempio)

