"""Logistica step 7 (richiesta #79, alternativa A scelta da Giulia il 04/12/2026): la bozza del programma della settimana.

Dalle richieste della settimana (Carichi «Richiesto») e dalle regole già nell'app l'app propone chi fa ogni carico e con quale mezzo:
- il mezzo giusto per il prodotto e il sito (eccezioni del sito, preferito del prodotto, del luogo: logistica.mezzo_per);
- i giorni in cui il luogo è aperto (avvisi con le date, giorni di apertura);
- gli autisti Sarco liberi quel giorno (in turno nell'area Trasporti, se il file turni c'è) e i mezzi senza scadenze passate o danni;
- i semirimorchi: per una consegna prima quello già carico per quel cliente, poi uno vuoto;
- le ore di guida (andata e ritorno, stima in linea d'aria × 1,3 a 60 km/h) e il ritorno a vuoto;
- se gli autisti Sarco non bastano, un vettore (prima quelli con contratto e con quella tratta).
Ogni voce va confermata a mano, una per una: niente «conferma tutto», perché con l'abitudine non la si guarderebbe più.
Con «Non va» si scrive perché e l'app ricalcola senza riproporre la scelta scartata.
"""

from datetime import timedelta

from django.utils import timezone

from . import logistica as lg
from . import trasporti as tr
from .gps import FATTORE_STRADA, VELOCITA_MEDIA_KMH, coordinate, distanza_km
from .models import (MEZZI_DI_CARICO, BozzaProgramma, Carico, EccezioneProdotto, LuogoTrasporti, MezzoTrasporto, Postazione, Servizio,
                     Turno, Vettore, VoceBozza)

ORE_GUIDA_MAX = 9
ORE_CARICO_SCARICO = 1.5
RITORNO_KM = 100
PAROLE_TIPO = {'VASCA': ('vasca',), 'CISTERNA': ('silos', 'cisterna')}


def sede():
    return LuogoTrasporti.objects.filter(tipo=LuogoTrasporti.Tipo.SEDE, attivo=True).order_by('pk').first()


def _ore(h):
    ore, minuti = int(h), int(round((h - int(h)) * 60))
    if minuti == 60:
        ore, minuti = ore + 1, 0
    return f'{ore} h' + (f' {minuti:02d}' if minuti else '')


def km_strada(a, b):
    ca, cb = coordinate(a), coordinate(b)
    if not ca or not cb:
        return None
    return distanza_km(*ca, *cb) * FATTORE_STRADA


def occupati_dai_servizi(lunedi):
    """{giorno: {'autisti': set, 'mezzi': set}} dai servizi già in programma quella settimana."""
    occ = {}
    for s in Servizio.objects.filter(data__range=(lunedi, lunedi + timedelta(days=6))).exclude(stato=Servizio.Stato.ANNULLATO):
        o = occ.setdefault(s.data, {'autisti': set(), 'mezzi': set()})
        if s.autista_id:
            o['autisti'].add(s.autista_id)
        o['mezzi'] |= {m for m in (s.mezzo_id, s.semirimorchio_id) if m}
    return occ


def _occupa(occ, v):
    """Segna autista e mezzi occupati quel giorno (e il giorno dopo per un viaggio di più di 9 ore). Un semirimorchio
    che finisce lontano (viaggio lungo) o che consegna il carico che aveva non si ripropone nella stessa settimana."""
    for i in range(v.get('giorni', 1)):
        o = occ.setdefault(v['giorno'] + timedelta(days=i), {'autisti': set(), 'mezzi': set()})
        if v.get('autista'):
            o['autisti'].add(v['autista'].pk)
        o['mezzi'] |= {m.pk for m in (v.get('mezzo'), v.get('semirimorchio')) if m}
    if v.get('semirimorchio') and (v.get('giorni', 1) > 1 or v.get('consuma')):
        occ.setdefault('settimana', set()).add(v['semirimorchio'].pk)


def _giorno_aperto(luogo, giorno, dopo=0):
    """Il primo giorno (da `giorno`, saltandone `dopo` aperti) in cui il luogo carica e scarica, entro 7 giorni."""
    g, saltati = giorno, 0
    for _ in range(8):
        stato = lg.giorno_del_luogo(luogo, g)['stato']
        if stato in ('aperto', 'limitato') and g.weekday() < 6:
            if saltati >= dopo:
                return g
            saltati += 1
        g += timedelta(days=1)
    return None


def _tipi_possibili(carico, escl):
    """I mezzi di carico per quel prodotto in quel sito, il primo è la regola dell'app; senza quelli scartati."""
    regola = lg.mezzo_per(carico.prodotto, carico.luogo) if carico.prodotto else None
    candidati = (carico.prodotto.ammessi() if carico.prodotto else []) or [k for k, _ in MEZZI_DI_CARICO]
    if carico.luogo.ammessi():
        candidati = [m for m in candidati if m in carico.luogo.ammessi()] or candidati
    ordine = ([regola[0]] if regola else []) + [m for m in candidati if not regola or m != regola[0]]
    tolti = set(escl.get('tipi', []))
    return [(m, regola[1] if regola and m == regola[0] else 'ammesso per il prodotto') for m in ordine if m not in tolti]


def _adatto(m, tipo):
    if m.tipo == tipo:
        return True
    if m.tipo == MezzoTrasporto.Tipo.SEMIRIMORCHIO:
        if tipo == 'SEMIRIM':
            return True
        return any(p in (m.carica or '').lower() for p in PAROLE_TIPO.get(tipo, ()))
    return False


def _libero(m, giorno, occ, escl):
    return (m.pk not in occ.get(giorno, {}).get('mezzi', set()) and m.pk not in escl.get('mezzi', [])
            and m.pk not in occ.get('settimana', set()) and not tr.blocchi_mezzo(m, giorno))


def _scegli_mezzo(carico, tipo, giorno, occ, escl, base=None):
    """(mezzo, semirimorchio, perché, consuma il carico) per un autista Sarco, o None se non c'è un mezzo libero di quel tipo."""
    mezzi = [m for m in MezzoTrasporto.objects.filter(attivo=True).order_by('targa') if _adatto(m, tipo) and _libero(m, giorno, occ, escl)]
    if not mezzi:
        return None
    perche = []
    semi = [m for m in mezzi if m.tipo == MezzoTrasporto.Tipo.SEMIRIMORCHIO]
    scelto, consuma = None, False
    if semi:
        stati = {m.pk: lg.stato_semirimorchio(m) for m in semi}
        nome = carico.luogo.nome
        if carico.verso == Carico.Verso.USCITA:
            scelto = next((m for m in semi if stati[m.pk]['stato'] == 'CARICO' and stati[m.pk]['per_chi'] == nome), None)
            if scelto:
                consuma = True
                st = stati[scelto.pk]
                perche.append((f'{scelto.targa} è già carico per {nome}' + (f' ({st["dove"]})' if st['dove'] and st['dove'] != '—' else ''), True))
                if st.get('sosta'):
                    perche.append((f'sosta {st["sosta"]}', True))
        if scelto is None:
            vuoti = [m for m in semi if stati[m.pk]['stato'] in ('VUOTO', 'NUOVO')]
            casa = base.nome if base else ''
            vuoti.sort(key=lambda m: stati[m.pk]['dove'] not in (casa, '—', ''))  # prima quelli già nel piazzale Sarco
            scelto = vuoti[0] if vuoti else None
            if scelto:
                dove = stati[scelto.pk]['dove']
                if dove and dove not in (casa, '—'):
                    perche.append((f'{scelto.targa} è vuoto ma a {dove}: va riportato a {casa or "Sarco"}', False))
                else:
                    perche.append((f'{scelto.targa} è vuoto' + (f' a {dove}' if dove and dove != '—' else ''), True))
    if scelto is not None:
        trattore = next((m for m in MezzoTrasporto.objects.filter(attivo=True, tipo=MezzoTrasporto.Tipo.TRATTORE).order_by('targa')
                         if _libero(m, giorno, occ, escl)), None)
        if trattore is None:
            return None
        return trattore, scelto, perche, consuma
    altri = [m for m in mezzi if m.tipo != MezzoTrasporto.Tipo.SEMIRIMORCHIO]
    if not altri:
        return None
    return altri[0], None, [(f'{altri[0].targa} è libero', True)], False


def _autisti(giorno, occ, escl):
    tutti = list(tr.autisti_dipendenti())
    in_turno = set(Turno.objects.filter(data=giorno, postazione=Postazione.AUTISTA).values_list('dipendente_id', flat=True))
    if in_turno:  # c'è il file turni di quel giorno: solo chi è nell'area Trasporti
        tutti = [d for d in tutti if d.pk in in_turno]
    tolti = set(escl.get('autisti', []))
    return [d for d in tutti if d.pk not in occ.get(giorno, {}).get('autisti', set()) and d.pk not in tolti]


def _vettore(carico, escl):
    tolti = set(escl.get('vettori', []))
    nome = carico.luogo.nome.lower()
    vv = [v for v in Vettore.objects.filter(attivo=True) if v.pk not in tolti]
    vv.sort(key=lambda v: (v.accordo != Vettore.Accordo.CONTRATTO, not any(p and p in nome for p in v.tratte.lower().replace(',', ' ').split() if len(p) > 3), v.nome))
    return vv[0] if vv else None


def proponi(carico, occ, escl=None, base=None):
    """La voce proposta per un carico: {'giorno', 'autista', 'vettore', 'mezzo', 'semirimorchio', 'tipo_mezzo', 'regole'}."""
    escl = escl or {}
    base = base or sede()
    regole = []
    giorno = _giorno_aperto(carico.luogo, carico.giorno, escl.get('giorni_dopo', 0)) or carico.giorno
    if giorno != carico.giorno:
        regole.append((f'spostato a {tr.nome_giorno(giorno)}: richiesto per {tr.nome_giorno(carico.giorno)}', False))
    tipi = _tipi_possibili(carico, escl)
    v = {'giorno': giorno, 'autista': None, 'vettore': None, 'mezzo': None, 'semirimorchio': None, 'tipo_mezzo': tipi[0][0] if tipi else ''}
    if tipi:
        regole.append((f'{lg.NOME_MEZZO[tipi[0][0]].lower()} per {carico.prodotto or "il carico"}: {tipi[0][1]}', True))
    else:
        regole.append(('nessun mezzo di carico possibile dopo le scelte scartate', False))
    # autista Sarco con un mezzo libero
    for d in _autisti(giorno, occ, escl):
        scelta = None
        for tipo, _ in tipi:
            scelta = _scegli_mezzo(carico, tipo, giorno, occ, escl, base)
            if scelta:
                if tipo != v['tipo_mezzo']:
                    regole.append((f'{lg.NOME_MEZZO[v["tipo_mezzo"]].lower()} non libero: si usa {lg.NOME_MEZZO[tipo].lower()}', False))
                    v['tipo_mezzo'] = tipo
                break
        if scelta is None:
            break  # nessun mezzo: inutile provare gli altri autisti
        v['autista'], (v['mezzo'], v['semirimorchio'], perche, v['consuma']) = d, scelta
        regole.append((f'{d.nome_breve} è libero {tr.nome_giorno(giorno)}', True))
        regole += perche
        break
    if v['autista'] is None:
        v['vettore'] = _vettore(carico, escl)
        if v['vettore']:
            regole.append(('autisti o mezzi Sarco già impegnati quel giorno', False))
            regole.append((f'{v["vettore"].nome}: ' + ('contratto' if v['vettore'].accordo == Vettore.Accordo.CONTRATTO else 'spot, da chiamare'), True))
        else:
            regole.append(('nessun autista o vettore libero: scegli a mano', False))
    # ore di guida e ritorno (solo per gli autisti Sarco)
    km = km_strada(base, carico.luogo) if v['autista'] else None
    if km is not None:
        ore = 2 * km / VELOCITA_MEDIA_KMH + ORE_CARICO_SCARICO
        regole.append((f'{_ore(ore)} di guida e carico su {ORE_GUIDA_MAX}' if ore <= ORE_GUIDA_MAX else f'{_ore(ore)} di guida: più di {ORE_GUIDA_MAX}, serve la nave o due giorni',
                       ore <= ORE_GUIDA_MAX))
        if ore > ORE_GUIDA_MAX:
            v['giorni'] = 2
        if carico.verso == Carico.Verso.USCITA:
            vicino = None
            for c in Carico.objects.filter(verso=Carico.Verso.ENTRATA, stato=Carico.Stato.RICHIESTO, giorno__range=(giorno, giorno + timedelta(days=1))).select_related('luogo'):
                d_km = km_strada(carico.luogo, c.luogo)
                if d_km is not None and d_km <= RITORNO_KM and (vicino is None or d_km < vicino[1]):
                    vicino = (c, d_km)
            regole.append((f'al ritorno può ritirare a {vicino[0].luogo} ({vicino[1]:.0f} km)', True) if vicino else ('torna vuoto', False))
    v['regole'] = [[t, ok] for t, ok in regole]
    return v


def _crea_voce(bozza, carico, v, **altro):
    return VoceBozza.objects.create(bozza=bozza, carico=carico, giorno=v['giorno'], autista=v['autista'], vettore=v['vettore'], mezzo=v['mezzo'],
                                    semirimorchio=v['semirimorchio'], tipo_mezzo=v['tipo_mezzo'], regole=v['regole'], **altro)


def attuale(lunedi):
    return BozzaProgramma.objects.filter(lunedi=lunedi, inviata_il__isnull=True).order_by('-creata_il').first()


def prepara(lunedi, chi=None, esempio=False):
    """Una bozza nuova per la settimana (quella non inviata di prima si butta)."""
    BozzaProgramma.objects.filter(lunedi=lunedi, inviata_il__isnull=True).delete()
    bozza = BozzaProgramma.objects.create(lunedi=lunedi, creata_da=chi, esempio=esempio)
    occ = occupati_dai_servizi(lunedi)
    base = sede()
    carichi = (Carico.objects.filter(giorno__range=(lunedi, lunedi + timedelta(days=6)), stato=Carico.Stato.RICHIESTO)
               .select_related('luogo', 'prodotto', 'cliente'))
    # prima le consegne (i semirimorchi carichi aspettano), poi i ritiri; giorno per giorno
    for c in sorted(carichi, key=lambda c: (c.giorno, c.verso != Carico.Verso.USCITA, c.luogo.nome, c.pk)):
        v = proponi(c, occ, base=base)
        _occupa(occ, v)
        _crea_voce(bozza, c, v)
    return bozza


def voci_attuali(bozza):
    """Le voci da mostrare: tutte, con quelle «Non va» subito sopra la loro ricalcolata."""
    voci = list(bozza.voci.select_related('carico__luogo', 'carico__prodotto', 'autista', 'vettore', 'mezzo', 'semirimorchio', 'confermata_da'))
    per_pk = {v.pk: v for v in voci}

    def radice(v):
        while v.sostituisce_id in per_pk:
            v = per_pk[v.sostituisce_id]
        return v

    return sorted(voci, key=lambda v: (v.giorno, radice(v).carico.verso != 'OUT', radice(v).pk, v.pk))


def conteggi(bozza):
    voci = list(bozza.voci.all())
    vive = [v for v in voci if v.stato != VoceBozza.Stato.NON_VA]
    return {'tutte': len(vive), 'confermate': sum(v.stato == VoceBozza.Stato.CONFERMATA for v in vive),
            'da_guardare': sum(v.da_guardare for v in vive), 'ricalcolate': sum(v.stato == VoceBozza.Stato.RICALCOLATA for v in vive),
            'pronta': bool(vive) and all(v.stato == VoceBozza.Stato.CONFERMATA for v in vive)}


def conferma(voce, chi=None):
    if voce.stato in (VoceBozza.Stato.DA_GUARDARE, VoceBozza.Stato.RICALCOLATA) and (voce.autista_id or voce.vettore_id):
        voce.stato, voce.confermata_da, voce.confermata_il = VoceBozza.Stato.CONFERMATA, chi, timezone.now()
        voce.save(update_fields=['stato', 'confermata_da', 'confermata_il'])
        return True
    return False


def riapri(voce):
    """Una voce confermata per sbaglio torna da guardare."""
    if voce.stato == VoceBozza.Stato.CONFERMATA:
        voce.stato = VoceBozza.Stato.RICALCOLATA if voce.sostituisce_id else VoceBozza.Stato.DA_GUARDARE
        voce.confermata_da = voce.confermata_il = None
        voce.save(update_fields=['stato', 'confermata_da', 'confermata_il'])


def non_va(voce, motivo_tipo, motivo, chi=None):
    """«Non va» con il perché: la voce resta scartata e l'app ne propone un'altra senza la scelta scartata."""
    escl = {k: list(v) if isinstance(v, list) else v for k, v in (voce.esclusioni or {}).items()}

    def aggiungi(chiave, valore):
        if valore and valore not in escl.setdefault(chiave, []):
            escl[chiave].append(valore)

    if motivo_tipo == VoceBozza.Motivo.MEZZO:
        aggiungi('tipi', voce.tipo_mezzo)
        aggiungi('mezzi', voce.semirimorchio_id or voce.mezzo_id)
    elif motivo_tipo == VoceBozza.Motivo.CHI:
        aggiungi('autisti', voce.autista_id)
        aggiungi('vettori', voce.vettore_id)
    elif motivo_tipo == VoceBozza.Motivo.GIORNO:
        escl['giorni_dopo'] = escl.get('giorni_dopo', 0) + 1
    else:
        aggiungi('mezzi', voce.semirimorchio_id or voce.mezzo_id)
        aggiungi('autisti', voce.autista_id)
        aggiungi('vettori', voce.vettore_id)
    voce.stato, voce.motivo_tipo, voce.motivo = VoceBozza.Stato.NON_VA, motivo_tipo, motivo[:300]
    voce.save(update_fields=['stato', 'motivo_tipo', 'motivo'])
    occ = occupati_dai_servizi(voce.bozza.lunedi)
    for altra in voce.bozza.voci.exclude(stato=VoceBozza.Stato.NON_VA).exclude(pk=voce.pk):
        testi = ' '.join(t for t, _ in altra.regole)
        _occupa(occ, {'giorno': altra.giorno, 'autista': altra.autista, 'mezzo': altra.mezzo, 'semirimorchio': altra.semirimorchio,
                      'giorni': 2 if 'due giorni' in testi else 1, 'consuma': 'è già carico per' in testi})
    v = proponi(voce.carico, occ, escl)
    v['regole'].insert(0, [f'ricalcolata dopo «{motivo[:80]}»', True])
    return _crea_voce(voce.bozza, voce.carico, v, stato=VoceBozza.Stato.RICALCOLATA, sostituisce=voce, esclusioni=escl)


def regola_possibile(voce):
    """Dopo un «Non va» sul mezzo: «Sabbia per Marsala: solo silos» si può salvare come eccezione del prodotto."""
    prima = voce.sostituisce
    return (prima is not None and prima.motivo_tipo == VoceBozza.Motivo.MEZZO and voce.carico.prodotto_id and voce.tipo_mezzo
            and not voce.regola_salvata and voce.tipo_mezzo != prima.tipo_mezzo)


def salva_regola(voce):
    prima = voce.sostituisce
    EccezioneProdotto.objects.update_or_create(prodotto=voce.carico.prodotto, luogo=voce.carico.luogo,
                                               defaults={'mezzo': voce.tipo_mezzo, 'nota': (prima.motivo if prima else '')[:200]})
    voce.regola_salvata = True
    voce.save(update_fields=['regola_salvata'])


def invia(bozza, chi=None):
    """Tutte le voci confermate: crea i servizi per gli autisti Sarco, affida i carichi ai vettori e manda il programma
    nell'app agli autisti Sarco. Restituisce (servizi creati, carichi ai vettori, saltati nell'invio)."""
    if not conteggi(bozza)['pronta'] or bozza.inviata_il:
        return None
    base = sede()
    servizi, vettori, giorni = 0, 0, set()
    for v in bozza.voci.exclude(stato=VoceBozza.Stato.NON_VA).select_related('carico__luogo', 'carico__prodotto', 'carico__cliente'):
        c = v.carico
        if c.stato != Carico.Stato.RICHIESTO:
            continue  # affidato a mano nel frattempo
        if c.giorno != v.giorno:
            lg.sposta(c, v.giorno, chi)
        if v.autista_id:
            entrata = c.verso == Carico.Verso.ENTRATA
            s = Servizio.objects.create(data=v.giorno, cliente=c.cliente, carico=c.luogo if entrata else base, scarico=base if entrata else c.luogo,
                                        cosa=str(c.prodotto or ''), quantita_t=c.quantita_t, mezzo=v.mezzo, semirimorchio=v.semirimorchio,
                                        autista=v.autista, note='dalla bozza della settimana', creato_da=chi)
            c.servizio = s
            c.save(update_fields=['servizio'])
            lg.affida(c, autista=v.autista, chi=chi)
            v.servizio = s
            v.save(update_fields=['servizio'])
            servizi += 1
            giorni.add(v.giorno)
        elif v.vettore_id:
            lg.affida(c, vettore=v.vettore, chi=chi)
            vettori += 1
    saltati = []
    for g in sorted(giorni):
        saltati += tr.invia_interni(g, chi)[2]
    bozza.inviata_il, bozza.inviata_da = timezone.now(), chi
    bozza.save(update_fields=['inviata_il', 'inviata_da'])
    return servizi, vettori, saltati
