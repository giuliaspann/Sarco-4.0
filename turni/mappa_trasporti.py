"""La mappa della Dashboard di Trasporti (step 3, richiesta #60, Giulia 02/12/2026): disegno vero dell'Italia e della Sicilia.

Il contorno viene da Natural Earth 1:50m (dati pubblici), in proiezione di Mercatore su un riquadro 760x900 che va
da 6,3° a 18,8° di longitudine e da 36,4° a 47,2° di latitudine. Senza servizi esterni: niente mappe da internet,
niente permessi in più per la sicurezza della pagina. Con il GPS dei mezzi (step 6) si potrà passare a una mappa
a tasselli con le strade.
"""

import math

from django.utils.html import escape
from django.utils.safestring import mark_safe

ITALIA = "M53,129L59,133L71,130L78,128L83,125L87,125L98,130L102,127L110,122L112,119L118,109L115,101L124,94L128,88L133,85L136,85L137,89L136,99L138,102L144,109L149,113L159,116L157,123L163,130L164,135L167,137L171,136L173,133L171,129L170,124L171,119L174,114L182,104L185,98L185,89L185,82L188,80L193,82L196,86L198,93L201,97L204,98L208,98L216,93L222,91L225,92L227,95L232,103L237,102L237,98L236,92L234,87L231,81L233,76L234,71L237,70L241,70L245,74L251,76L255,76L255,73L255,70L253,66L253,60L256,49L263,50L270,50L274,55L278,56L284,57L288,56L292,49L296,42L303,39L314,38L320,37L325,37L330,38L334,38L346,33L357,30L357,34L355,38L357,43L363,51L367,58L370,63L376,65L383,67L389,67L395,69L417,74L427,75L436,75L448,78L447,83L444,84L440,87L435,91L430,96L429,101L430,104L433,104L436,104L439,106L444,108L443,112L439,115L436,120L436,124L442,125L440,137L446,141L449,143L456,150L459,156L453,158L449,158L453,155L444,142L440,142L434,148L419,142L416,145L414,149L408,154L401,156L392,162L384,166L377,169L373,168L379,162L376,161L368,166L364,170L362,176L361,187L364,190L371,204L378,210L377,216L375,220L370,224L366,221L362,231L366,255L371,272L376,279L388,291L401,297L424,316L437,322L440,326L448,340L454,357L461,384L466,397L477,412L498,433L517,448L535,458L549,459L582,457L588,458L594,461L595,467L593,471L586,476L579,482L578,491L585,497L617,513L649,526L660,533L671,544L700,558L705,565L722,580L730,592L731,601L728,610L726,617L723,623L716,621L707,614L695,588L672,585L667,583L659,578L658,575L656,572L645,569L639,574L632,584L624,599L616,620L615,629L620,637L633,642L643,649L650,657L651,675L654,686L649,692L641,691L629,694L621,701L617,708L618,724L616,731L601,743L593,755L591,760L588,766L568,766L563,759L563,748L567,742L574,739L579,725L577,715L580,711L583,708L588,706L596,704L597,690L591,684L589,675L586,659L576,638L570,619L566,610L560,605L548,605L542,604L522,591L521,585L524,580L522,573L519,566L516,560L511,557L502,559L499,561L493,560L489,563L486,563L493,553L491,550L484,546L475,545L472,545L470,548L469,542L457,521L450,513L446,511L440,513L428,509L421,509L418,510L412,512L409,510L398,499L385,494L360,467L352,457L336,446L326,429L318,423L306,418L303,419L299,421L294,419L297,417L298,410L285,393L277,388L274,385L273,380L271,377L267,375L264,376L259,375L260,367L261,361L260,355L256,342L248,330L244,303L240,295L232,289L213,282L187,264L181,264L166,257L156,256L143,262L128,279L115,297L111,301L95,307L81,310L80,305L80,302L82,298L86,293L90,288L92,284L91,281L89,277L73,280L70,279L60,274L50,267L45,263L44,258L45,255L44,252L42,248L44,244L47,238L49,234L52,233L51,222L48,219L45,219L40,217L36,214L35,210L33,206L30,202L30,198L33,195L38,195L42,196L50,189L53,189L56,187L58,178L60,175L59,172L52,165L49,158L44,151L40,148L39,145L39,142L40,139L48,134ZM376,299L378,294L377,291L373,292L371,296L373,299ZM252,384L254,387L253,391L254,395L249,391L241,393L237,393L236,389L244,387L250,386ZM462,554L458,554L458,550L464,552ZM350,854L344,853L344,849L349,849L350,853ZM559,745L555,754L553,757L539,778L537,783L536,788L535,792L533,797L531,802L531,808L532,811L537,815L539,818L535,821L539,826L542,829L542,832L542,835L536,841L534,844L532,848L531,852L532,856L532,859L525,859L518,857L512,858L502,853L499,853L496,851L488,838L481,833L474,828L467,828L460,829L454,826L441,817L428,810L422,806L420,803L417,801L409,798L402,794L399,793L392,794L389,794L385,792L379,786L374,778L373,775L376,766L380,758L383,755L387,753L391,748L398,757L401,759L404,758L410,755L410,752L416,747L424,747L427,748L429,752L432,753L436,754L447,762L450,763L453,763L462,760L469,759L483,760L490,758L496,758L503,755L509,750L513,749L516,749L524,749L532,750L535,749L538,746L542,744L545,745L555,740L559,739L563,741ZM207,541L210,546L217,566L217,570L216,575L214,578L208,588L209,597L211,602L212,608L210,615L206,659L204,667L203,673L199,675L193,673L186,669L182,670L179,671L176,670L173,668L171,683L168,689L163,693L158,693L153,691L149,691L146,689L143,684L139,677L135,670L135,664L134,649L135,646L137,643L138,636L137,631L141,631L142,627L143,622L140,617L135,616L134,611L135,606L138,603L138,599L139,586L135,582L134,575L132,570L128,566L124,562L122,559L121,549L123,541L124,538L129,543L132,543L138,544L145,543L152,540L159,535L170,523L176,520L180,517L181,512L187,516L191,516L197,519L199,523L202,527L206,530L203,537ZM139,681L136,688L132,683L132,678L137,679ZM128,528L126,532L123,531L126,524L130,522L129,526Z"

# proiezione: gli stessi numeri usati per disegnare il contorno
_S, _TX, _TY = 3398.4641, -364.6931, 3201.9477
VISTE = {'italia': (20, 20, 720, 860), 'sicilia': (305, 722, 276, 168)}
COLORI = {'PROGRAMMATO': '#5b8def', 'IN_ORARIO': '#2fbf71', 'PROBLEMA': '#f0a03a', 'IN_RITARDO': '#ef5a50', 'CONCLUSO': '#9fb3bd', 'NAVE': '#7fb7ff'}
CITTA = {'Milano': (45.464, 9.19), 'Torino': (45.07, 7.686), 'Genova': (44.407, 8.934), 'Venezia': (45.44, 12.33), 'Firenze': (43.77, 11.256),
         'Roma': (41.903, 12.496), 'Napoli': (40.852, 14.268), 'Bari': (41.117, 16.871), 'Cagliari': (39.22, 9.11), 'Palermo': (38.116, 13.361),
         'Catania': (37.502, 15.087), 'Messina': (38.193, 15.554)}
# posizione dei luoghi conosciuti finché il collega della logistica non manda le coordinate vere
POSIZIONI_NOTE = {'marsala': (37.799, 12.437), 'palermo': (38.116, 13.361), 'enna': (37.567, 14.279), 'mazara': (37.651, 12.588),
                  'trapani': (38.017, 12.513), 'catania': (37.502, 15.087), 'siracusa': (37.075, 15.29), 'agrigento': (37.31, 13.576),
                  'napoli': (40.852, 14.268), 'ottaviano': (40.85, 14.479), 'bari': (41.117, 16.871), 'messina': (38.193, 15.554),
                  'mulino': (37.82, 12.47), 'cantine fina': (37.76, 12.47), 'sicilfert': (37.73, 12.56)}


def proietta(lat, lon):
    x = _S * math.radians(lon) + _TX
    y = _TY - _S * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    return round(x, 1), round(y, 1)


def posizione(luogo):
    """(x, y) sulla mappa: dalle coordinate del luogo, altrimenti dal nome se è un posto conosciuto."""
    if luogo is None:
        return None
    if luogo.latitudine is not None and luogo.longitudine is not None:
        return proietta(float(luogo.latitudine), float(luogo.longitudine))
    nome = luogo.nome.lower()
    for chiave, (lat, lon) in POSIZIONI_NOTE.items():
        if chiave in nome:
            return proietta(lat, lon)
    return None


def svg(percorsi, vista='italia'):
    """percorsi: [{'da': (x,y), 'a': (x,y), 'stato': codice, 'pos': 0..1 o None, 'titolo': testo, 'url': link}]"""
    x0, y0, w, h = VISTE.get(vista, VISTE['italia'])
    k = 1.0 if vista == 'italia' else 0.32
    p = [f'<rect x="{x0}" y="{y0}" width="{w}" height="{h}" fill="#062634"/>',
         f'<path d="{ITALIA}" fill="#14506b" stroke="#2f7896" stroke-width="{1.2 * k:.2f}"/>']
    for x in range(0, 760, 60):
        p.append(f'<line x1="{x}" y1="0" x2="{x}" y2="900" stroke="#fff" stroke-opacity=".04" stroke-width="{k:.2f}"/>')
    for y in range(0, 900, 60):
        p.append(f'<line x1="0" y1="{y}" x2="760" y2="{y}" stroke="#fff" stroke-opacity=".04" stroke-width="{k:.2f}"/>')
    if vista == 'italia':
        for nome, (lat, lon) in CITTA.items():
            x, y = proietta(lat, lon)
            p.append(f'<circle cx="{x}" cy="{y}" r="2.5" fill="#a9c8d6"/><text x="{x + 6}" y="{y - 5}" font-size="13" font-weight="600" fill="#cfe3ec">{nome}</text>')
    etichette = {}
    for r in percorsi:
        (x1, y1), (x2, y2) = r['da'], r['a']
        colore = COLORI.get(r['stato'], '#9fb3bd')
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2 - max(abs(x2 - x1), abs(y2 - y1)) * 0.25
        tratto = f' stroke-dasharray="{6 * k:.1f} {5 * k:.1f}"' if r['stato'] in ('PROGRAMMATO', 'NAVE') else ''
        titolo = escape(r['titolo'])
        spessore = 3.2 * k * (1.7 if r.get('scelto') else 1)
        tenue = ' opacity=".45"' if any(q.get('scelto') for q in percorsi) and not r.get('scelto') else ''
        p.append(f'<a href="{escape(r["url"])}"{tenue}><title>{titolo}</title>'
                 f'<path d="M{x1} {y1} Q{mx:.1f} {my:.1f} {x2} {y2}" fill="none" stroke="{colore}" stroke-width="{spessore:.2f}" stroke-linecap="round"{tratto}/>')
        if r.get('punto') or r.get('pos') is not None:
            if r.get('punto'):  # posizione vera dal GPS
                px, py = r['punto']
            else:  # posizione ricavata dagli orari
                t = r['pos']
                px = (1 - t) ** 2 * x1 + 2 * (1 - t) * t * mx + t * t * x2
                py = (1 - t) ** 2 * y1 + 2 * (1 - t) * t * my + t * t * y2
            p.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{15 * k:.1f}" fill="{colore}" opacity=".25"/>'
                     f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{7 * k:.1f}" fill="#062634" stroke="{colore}" stroke-width="{3.2 * k:.2f}"/>')
        p.append('</a>')
        if vista == 'sicilia':
            for (x, y), nome in ((r['da'], r['da_nome']), (r['a'], r['a_nome'])):
                etichette[(x, y)] = nome
    # luoghi vicini (es. tutti quelli di Marsala): un solo gruppo, con i nomi uno sotto l'altro e non uno sopra l'altro
    gruppi = []
    for (x, y), nome in sorted(etichette.items(), key=lambda v: (v[0][1], v[0][0])):
        g = next((g for g in gruppi if abs(g['x'] - x) < 9 and abs(g['y'] - y) < 9), None)
        if g is None:
            gruppi.append({'x': x, 'y': y, 'punti': [(x, y)], 'nomi': [nome]})
        else:
            g['punti'].append((x, y))
            if nome not in g['nomi']:
                g['nomi'].append(nome)
    for g in gruppi:
        for x, y in g['punti']:
            p.append(f'<circle cx="{x}" cy="{y}" r="1.1" fill="#fff"/>')
        a_sinistra = g['x'] < 400  # sulla costa ovest le scritte vanno in mare, a sinistra del punto
        tx = g['x'] - 7 if a_sinistra else g['x'] + 3
        ancora = 'end' if a_sinistra else 'start'
        ty = g['y'] - (len(g['nomi']) - 1) * 2.6
        for i, nome in enumerate(g['nomi']):
            p.append(f'<text x="{tx}" y="{ty + i * 5.2 + 1.5:.1f}" font-size="4.2" font-weight="700" fill="#fff" text-anchor="{ancora}" '
                     f'paint-order="stroke" stroke="#062634" stroke-width="1">{escape(nome)}</text>')
    return mark_safe(f'<svg class="trd-svg" viewBox="{x0} {y0} {w} {h}" role="img" aria-label="Mappa dei servizi" font-family="Source Sans 3, sans-serif">' + ''.join(p) + '</svg>')
