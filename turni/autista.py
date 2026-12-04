"""App dell'autista (Trasporti step 5, richiesta #62, Giulia 02/12/2026), sul modello DOT.

L'autista interno vede l'itinerario del giorno (timeline delle tappe), la prossima tappa con l'orario previsto e la
mappa, e quattro tasti: Carico, Scarico, Mezzo, Problema. Ogni tasto registra un EventoServizio con l'ora e, se il
telefono la dà, la posizione; lo stato del servizio cambia subito anche nella Dashboard del PC.

Decisioni di Giulia (02/12/2026): Carico e Scarico non chiedono conferme; Mezzo = cambio camion oppure aggancio /
sgancio del semirimorchio; Problema chiede cosa succede, mette il servizio in «Problema», avvisa la logistica e
permette di allegare la foto del DDT o del FIR.
"""

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.urls import reverse
from django.utils import timezone

from .trasporti import url_servizio  # noqa: F401  (dove porta una notifica per l'autista)
from .models import DocumentoServizio, EventoServizio, LuogoTrasporti, MezzoTrasporto, Servizio

MOTIVI_PROBLEMA = [
    'Mezzo fermo per più di 15 minuti',
    'Guasto al mezzo',
    'Attesa lunga al carico o allo scarico',
    'Traffico o incidente',
    'Problema con i documenti',
    'Altro',
]
TRAINATI = (MezzoTrasporto.Tipo.SEMIRIMORCHIO, MezzoTrasporto.Tipo.RIMORCHIO, MezzoTrasporto.Tipo.CISTERNA, MezzoTrasporto.Tipo.VASCA)
FOTO_MAX = 15 * 1024 * 1024


def servizi_del_giorno(dip, giorno):
    """I servizi che l'ufficio ha mandato all'autista per quel giorno (quelli non ancora inviati non si vedono)."""
    return list(Servizio.objects.filter(autista=dip, data=giorno, inviato_il__isnull=False).exclude(stato=Servizio.Stato.ANNULLATO)
                .select_related('cliente', 'carico', 'scarico', 'mezzo', 'semirimorchio').prefetch_related('eventi'))


def _fatti(s):
    tipi = {e.tipo for e in s.eventi.all()}
    carico = EventoServizio.Tipo.CARICO in tipi
    scarico = EventoServizio.Tipo.SCARICO in tipi or s.stato == Servizio.Stato.CONCLUSO
    return carico or scarico, scarico


def tappe(servizi):
    """Le tappe della giornata in ordine di ora (carico e scarico di ogni servizio); la prima non fatta è la prossima."""
    out = []
    for s in servizi:
        carico_fatto, scarico_fatto = _fatti(s)
        ora_scarico = s.scarico_stimato or s.ora_scarico
        out.append({'s': s, 'tipo': 'carico', 'nome': 'Carico', 'ora': s.ora_carico, 'piano': s.ora_carico, 'luogo': s.carico,
                    'fatta': carico_fatto})
        out.append({'s': s, 'tipo': 'scarico', 'nome': 'Scarico', 'ora': ora_scarico, 'piano': s.ora_scarico or ora_scarico,
                    'luogo': s.scarico, 'fatta': scarico_fatto})
    # l'ordine è quello del programma; l'ora mostrata è la stimata (un ritardo non fa saltare lo scarico dopo il carico seguente)
    out.sort(key=lambda t: (t['piano'] or datetime.max.time(), t['s'].pk, t['tipo'] != 'carico'))
    prossima = next((t for t in out if not t['fatta']), None)
    for t in out:
        t['prossima'] = t is prossima
        t['breve'] = breve(t['luogo'])
    return out, prossima


def breve(luogo):
    """Il nome corto del luogo per la timeline (l'ultima parola utile: «Sarco Marsala» → «Marsala»)."""
    if luogo is None:
        return 'da definire'
    nome = str(luogo).replace(',', ' ').replace('·', ' ').split()
    return nome[-1] if nome else str(luogo)


def _coordinata(v, limite):
    try:
        d = Decimal(str(v)).quantize(Decimal('0.000001'))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if -limite <= d <= limite else None


def posizione(dati):
    """(lat, lon) dal modulo, se il telefono le ha date; altrimenti (None, None)."""
    lat, lon = _coordinata(dati.get('lat'), 90), _coordinata(dati.get('lon'), 180)
    return (lat, lon) if lat is not None and lon is not None else (None, None)


def _evento(s, tipo, chi, testo, pos, mappa=True):
    """L'evento del tasto; se il telefono ha dato la posizione, va anche tra le posizioni del mezzo (fonte APP, step 6),
    così la mappa e l'arrivo stimato della Dashboard si aggiornano subito."""
    e = EventoServizio.objects.create(servizio=s, tipo=tipo, autore=chi, testo=testo[:300], latitudine=pos[0], longitudine=pos[1])
    if mappa and pos[0] is not None and s.mezzo_id:
        from . import gps
        from .models import PosizioneMezzo
        gps.registra_posizione(s.mezzo, pos[0], pos[1], fonte=PosizioneMezzo.Fonte.APP, servizio=s)
    return e


def carico(s, chi, pos=(None, None)):
    if s.stato == Servizio.Stato.PROGRAMMATO:
        s.stato = Servizio.Stato.IN_ORARIO
        s.save(update_fields=['stato'])
    return _evento(s, EventoServizio.Tipo.CARICO, chi, f'Caricato a {s.carico or "carico"}', pos)


def scarico(s, chi, pos=(None, None)):
    s.stato = Servizio.Stato.CONCLUSO
    s.save(update_fields=['stato'])
    return _evento(s, EventoServizio.Tipo.SCARICO, chi, f'Scaricato a {s.scarico or "destinazione"} · servizio concluso', pos)


def problema(s, chi, motivo, nota='', foto=(), pos=(None, None)):
    """foto: [(tipo DDT/FIR, file)]. Il servizio passa a «Problema» e la logistica riceve subito l'avviso."""
    from . import push
    from .trasporti import responsabili_logistica

    s.stato = Servizio.Stato.PROBLEMA
    s.save(update_fields=['stato'])
    testo = motivo + (f': {nota.strip()}' if nota.strip() else '')
    evento = _evento(s, EventoServizio.Tipo.PROBLEMA, chi, testo, pos)
    for tipo, f in foto:
        d = DocumentoServizio.objects.create(servizio=s, tipo=tipo, file=f, nome=(f.name or tipo)[:150], caricato_da=chi)
        _evento(s, EventoServizio.Tipo.DOCUMENTO, chi, f'{d.get_tipo_display()} fotografato dall\'autista', pos, mappa=False)
    ids = responsabili_logistica() - {getattr(chi, 'pk', None)}
    if ids:
        dip = getattr(chi, 'dipendente', None)
        nome = dip.nome_breve if dip else "L'autista"
        push.invia(ids, f'⚠️ {s.numero}: problema', f'{nome} · {s.tratta} · {testo}'[:250],
                   f'/turni/pc/trasporti/dashboard/?s={s.pk}', mittente=chi)
    return evento


def cambio_camion(s, chi, nuovo, pos=(None, None)):
    vecchio = s.mezzo
    s.mezzo = nuovo
    s.save(update_fields=['mezzo'])
    prima = f' al posto di {vecchio.targa}' if vecchio and vecchio.pk != nuovo.pk else ''
    return _evento(s, EventoServizio.Tipo.MEZZO, chi, f'Cambio camion: {nuovo.targa}{prima}', pos)


def aggancio(s, chi, semi, pos=(None, None)):
    s.semirimorchio = semi
    s.save(update_fields=['semirimorchio'])
    return _evento(s, EventoServizio.Tipo.MEZZO, chi, f'Agganciato {semi.targa}', pos)


def sgancio(s, chi, semi, luogo=None, pos=(None, None)):
    """Il semirimorchio resta sul servizio (per esempio viaggia in nave da solo): si segna solo dove è stato lasciato."""
    return _evento(s, EventoServizio.Tipo.MEZZO, chi, f'Sganciato {semi.targa}' + (f' a {luogo}' if luogo else ''), pos)


def camion():
    return MezzoTrasporto.objects.filter(attivo=True).exclude(tipo__in=TRAINATI).order_by('targa')


def trainati():
    return MezzoTrasporto.objects.filter(attivo=True, tipo__in=TRAINATI).order_by('targa')


def luoghi():
    return LuogoTrasporti.objects.filter(attivo=True).order_by('nome')


def foto_valida(f):
    return f is not None and f.size <= FOTO_MAX


def e_autista(dip, giorno=None):
    """Ha la competenza di autista secondo il file turni (Giulia, 03/12/2026): un turno nell'area Trasporti o con il ruolo
    «Aut», anche come secondo incarico, negli ultimi 90 giorni o nelle settimane già caricate. La mansione scritta a mano
    nell'app non basta: per ora la sezione la vedono solo i dipendenti Sarco che il file turni mette alla guida."""
    from django.db.models import Q

    from .models import Postazione, Turno

    if dip is None:
        return False
    da = (giorno or timezone.localdate()) - timedelta(days=90)
    return Turno.objects.filter(dipendente=dip, data__gte=da).filter(
        Q(postazione=Postazione.AUTISTA) | Q(ruolo__iexact='Aut') | Q(incarichi__contains='AUTISTA/')).exists()


def oggi_per(dip, giorno=None):
    """Per il tasto «Trasporti» in Oggi: (servizi di oggi, quanti ancora da finire), o None se oggi non guida."""
    giorno = giorno or timezone.localdate()
    if not e_autista(dip, giorno):
        return None
    servizi = servizi_del_giorno(dip, giorno)
    if not servizi:
        return None
    return len(servizi), sum(1 for s in servizi if s.stato != Servizio.Stato.CONCLUSO)


# ---------------------------------------------------------------- presa in consegna e danni dei mezzi (Logistica step 6, richiesta #78)
# Come nel car sharing: chi prende un semirimorchio, un trattore o un camion dice se è in ordine o segna i danni con la foto.

FOTO_MEZZO_MAX = 10 * 1024 * 1024
FOTO_MEZZO_FORMATI = ('.jpg', '.jpeg', '.png', '.heic', '.heif')


def foto_mezzo_valida(f):
    import os
    return f is not None and 0 < f.size <= FOTO_MEZZO_MAX and os.path.splitext(f.name or '')[1].lower() in FOTO_MEZZO_FORMATI


def leggi_danno(dati, file):
    """Il modulo del danno (foto, cosa, utilizzabile): (dati per registra_evento_mezzo, None) oppure (None, errore)."""
    foto, foto2 = file.get('foto_danno'), file.get('foto_danno2')
    cosa = (dati.get('danno_cosa') or '').strip()[:300]
    uso = dati.get('utilizzabile')
    if foto is None:
        return None, 'Fai la foto del danno.'
    if not foto_mezzo_valida(foto) or (foto2 is not None and not foto_mezzo_valida(foto2)):
        return None, 'La foto deve essere JPG, PNG o HEIC, al massimo 10 MB.'
    if not cosa:
        return None, 'Scrivi cosa è danneggiato.'
    if uso not in ('si', 'no'):
        return None, 'Scegli «Lo uso lo stesso» o «Non utilizzabile».'
    return {'foto': foto, 'foto2': foto2, 'descrizione': cosa, 'utilizzabile': uso == 'si'}, None


def leggi_condizioni(dati, file):
    """«In ordine» o «Segna danni» alla presa in consegna: ('IN_ORDINE', {}, None), ('DANNO', {...}, None) o (None, None, errore)."""
    scelta = dati.get('condizioni')
    if scelta == 'ordine':
        return 'IN_ORDINE', {}, None
    if scelta == 'danni':
        danno, errore = leggi_danno(dati, file)
        return ('DANNO', danno, None) if danno else (None, None, errore)
    return None, None, 'Di\' se il mezzo è in ordine o segna i danni.'


def registra_condizioni(mezzo, tipo, danno, dip, chi, pos=(None, None), luogo=None, luogo_testo=''):
    from . import logistica as lg
    return lg.registra_evento_mezzo(mezzo, tipo, luogo=luogo, luogo_testo=luogo_testo, autista=dip, dall_app=True, chi=chi,
                                    latitudine=pos[0], longitudine=pos[1], **(danno or {}))


def testo_condizioni(e):
    if e.tipo == 'IN_ORDINE':
        return f'{e.mezzo.targa} preso in consegna: in ordine.'
    return (f'Danno di {e.mezzo.targa} segnalato' + (': non utilizzabile' if e.utilizzabile is False else '')
            + ('. La manutenzione è avvisata.' if e.intervento_id else '. L\'ufficio lo vede nella scheda Mezzi.'))
