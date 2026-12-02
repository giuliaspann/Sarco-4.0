"""Posizioni dei mezzi e calcoli automatici (step 6 dei Trasporti, richiesta #63, Giulia 02/12/2026).

Le posizioni arrivano da chiunque le sappia mandare: oggi l'app dell'autista (step 5), domani i geolocalizzatori,
quando ci sarà un accesso ai loro dati (il fornitore attuale, Tracker One, sul sito non offre collegamenti).
Da qui si calcolano l'ora di arrivo stimata, «In ritardo», «Mezzo fermo» e «In nave».
"""

import math
from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from .models import EventoServizio, MezzoTrasporto, PosizioneMezzo, Servizio

FERMO_DOPO_MIN = 15        # fermo da più di 15 minuti durante un servizio = problema
FERMO_RAGGIO_KM = 0.2      # entro 200 metri vuol dire «non si è mosso»
RECENTE_MIN = 30           # una posizione più vecchia di così non conta più per la mappa
VELOCITA_MEDIA_KMH = 60    # per stimare l'arrivo: camion su strade siciliane
FATTORE_STRADA = 1.3       # la strada è più lunga della linea d'aria
TOLLERANZA_MIN = 10        # fino a 10 minuti oltre l'ora prevista è ancora «in orario»


def distanza_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = (math.radians(float(v)) for v in (lat1, lon1, lat2, lon2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def coordinate(luogo):
    """(lat, lon) del luogo: le sue coordinate o, se mancano, quelle conosciute dal nome."""
    if luogo is None:
        return None
    if luogo.latitudine is not None and luogo.longitudine is not None:
        return float(luogo.latitudine), float(luogo.longitudine)
    from .mappa_trasporti import POSIZIONI_NOTE

    nome = luogo.nome.lower()
    return next((v for k, v in POSIZIONI_NOTE.items() if k in nome), None)


def _mezzi(s):
    return [m for m in (s.mezzo_id, s.semirimorchio_id) if m]


def in_nave(s, adesso):
    return bool(s.imbarco_il and s.imbarco_il <= adesso and (s.sbarco_il is None or adesso < s.sbarco_il))


def servizio_in_corso(mezzo, adesso):
    """Il servizio di oggi che il mezzo sta facendo: il più recente già iniziato, altrimenti il primo che inizierà."""
    oggi = timezone.localdate(adesso)
    servizi = list(Servizio.objects.filter(Q(mezzo=mezzo) | Q(semirimorchio=mezzo), data=oggi)
                   .exclude(stato__in=[Servizio.Stato.CONCLUSO, Servizio.Stato.ANNULLATO]).order_by('ora_carico', 'pk'))
    ora = timezone.localtime(adesso).time()
    iniziati = [s for s in servizi if s.ora_carico is None or s.ora_carico <= ora]
    return (iniziati[-1] if iniziati else (servizi[0] if servizi else None))


def registra_posizione(mezzo, lat, lon, quando=None, velocita=None, fonte=PosizioneMezzo.Fonte.GPS, servizio=None):
    """Salva una posizione e aggiorna subito il servizio del mezzo. Restituisce la posizione salvata."""
    quando = quando or timezone.now()
    servizio = servizio or servizio_in_corso(mezzo, quando)
    p = PosizioneMezzo.objects.create(mezzo=mezzo, servizio=servizio, quando=quando, fonte=fonte,
                                      latitudine=Decimal(str(round(float(lat), 6))), longitudine=Decimal(str(round(float(lon), 6))),
                                      velocita_kmh=velocita)
    if servizio:
        valuta(servizio, timezone.now())
    return p


def situazione(s, adesso):
    """Cosa dice il GPS del servizio: {'ultima', 'recente', 'nave', 'fermo_dal', 'fermo_min', 'eta', 'km'}."""
    r = {'ultima': None, 'recente': False, 'nave': in_nave(s, adesso), 'fermo_dal': None, 'fermo_min': 0, 'eta': None, 'km': None}
    mezzi = _mezzi(s)
    if not mezzi:
        return r
    # solo le posizioni di questo servizio: lo stesso mezzo può fare più viaggi nello stesso giorno
    inizio = timezone.make_aware(datetime.combine(s.data, datetime.min.time()))
    posizioni = list(PosizioneMezzo.objects.filter(mezzo_id__in=mezzi, servizio=s, quando__gte=inizio, quando__lte=adesso)
                     .order_by('-quando', '-pk')[:200])
    if not posizioni:
        return r
    ultima = posizioni[0]
    r['ultima'] = ultima
    r['recente'] = adesso - ultima.quando <= timedelta(minutes=RECENTE_MIN)
    if r['nave'] or not r['recente']:
        return r
    # fermo: da quando le posizioni restano tutte entro 200 m dall'ultima
    fermo_dal = ultima.quando
    for p in posizioni[1:]:
        if distanza_km(p.latitudine, p.longitudine, ultima.latitudine, ultima.longitudine) > FERMO_RAGGIO_KM:
            break
        fermo_dal = p.quando
    vicino_a_luogo = any(c and distanza_km(c[0], c[1], ultima.latitudine, ultima.longitudine) * 1000 <= (l.raggio_m or 500)
                         for l, c in ((l, coordinate(l)) for l in (s.carico, s.scarico) if l))
    if not vicino_a_luogo:  # al carico e allo scarico fermarsi è normale
        r['fermo_dal'] = fermo_dal
        r['fermo_min'] = int((adesso - fermo_dal).total_seconds() // 60)
    arrivo = coordinate(s.scarico)
    if arrivo:
        km = distanza_km(ultima.latitudine, ultima.longitudine, *arrivo) * FATTORE_STRADA
        r['km'] = round(km)
        r['eta'] = max(adesso, ultima.quando) + timedelta(hours=km / VELOCITA_MEDIA_KMH)
    return r


def _evento_gps_dopo(s, tipo, da):
    return s.eventi.filter(tipo=tipo, autore__isnull=True, testo__startswith='GPS', quando__gte=da).exists()


def valuta(s, adesso=None):
    """Aggiorna lo stato del servizio da quello che dice il GPS. Non tocca servizi conclusi, annullati o in nave
    e non abbassa mai uno stato messo a mano (un problema resta tale finché l'ufficio non lo chiude)."""
    from . import push
    from .trasporti import responsabili_logistica

    adesso = adesso or timezone.now()
    if s.stato in (Servizio.Stato.CONCLUSO, Servizio.Stato.ANNULLATO) or s.data != timezone.localdate(adesso):
        return None
    g = situazione(s, adesso)
    if g['nave'] or not g['recente']:
        return g
    url = f'/turni/pc/trasporti/dashboard/?s={s.pk}'
    if g['fermo_min'] >= FERMO_DOPO_MIN and not _evento_gps_dopo(s, EventoServizio.Tipo.PROBLEMA, g['fermo_dal']):
        testo = f'GPS · mezzo fermo da {g["fermo_min"]} minuti, lontano da carico e scarico'
        EventoServizio.objects.create(servizio=s, tipo=EventoServizio.Tipo.PROBLEMA, testo=testo, quando=adesso)
        if s.stato != Servizio.Stato.PROBLEMA:
            s.stato = Servizio.Stato.PROBLEMA
            s.save(update_fields=['stato'])
        ids = responsabili_logistica()
        if ids:
            push.invia(ids, f'{s.numero}: mezzo fermo', f'{s.chi_guida} · {s.tratta} · fermo da {g["fermo_min"]} minuti', url)
    if g['eta'] and s.ora_scarico:
        previsto = timezone.make_aware(datetime.combine(s.data, s.ora_scarico))
        ritardo = int((g['eta'] - previsto).total_seconds() // 60)
        if ritardo > TOLLERANZA_MIN:
            arrotondato = int(math.ceil(ritardo / 5) * 5)
            peggiora = s.stato == Servizio.Stato.IN_RITARDO and arrotondato >= s.ritardo_min + 15
            if s.stato in (Servizio.Stato.PROGRAMMATO, Servizio.Stato.IN_ORARIO) or peggiora:
                s.stato, s.ritardo_min = Servizio.Stato.IN_RITARDO, arrotondato
                s.save(update_fields=['stato', 'ritardo_min'])
                EventoServizio.objects.create(servizio=s, tipo=EventoServizio.Tipo.RITARDO, quando=adesso,
                                              testo=f'GPS · arrivo stimato {timezone.localtime(g["eta"]):%H:%M}, circa {arrotondato} minuti di ritardo')
            elif s.stato == Servizio.Stato.PROBLEMA and abs(arrotondato - s.ritardo_min) >= 5:
                s.ritardo_min = arrotondato  # resta «Problema», ma la cronologia mostra l'ora di arrivo stimata
                s.save(update_fields=['ritardo_min'])
        elif s.stato == Servizio.Stato.PROGRAMMATO:
            s.stato = Servizio.Stato.IN_ORARIO  # il mezzo si muove e arriva in tempo
            s.save(update_fields=['stato'])
    return g


def aggiorna_oggi(adesso=None):
    """Rivaluta tutti i servizi di oggi che hanno un mezzo (la Dashboard lo chiama a ogni apertura)."""
    adesso = adesso or timezone.now()
    servizi = Servizio.objects.filter(data=timezone.localdate(adesso)).exclude(
        stato__in=[Servizio.Stato.CONCLUSO, Servizio.Stato.ANNULLATO]).filter(Q(mezzo__isnull=False) | Q(semirimorchio__isnull=False))
    return {s.pk: valuta(s, adesso) for s in servizi.select_related('carico', 'scarico')}


def trova_mezzo(codice):
    """Il mezzo dal codice del geolocalizzatore o dalla targa (senza spazi, maiuscole o minuscole)."""
    codice = ''.join((codice or '').split()).upper()
    if not codice:
        return None
    return (MezzoTrasporto.objects.filter(codice_gps__iexact=codice).first()
            or MezzoTrasporto.objects.filter(targa__iexact=codice).first())
