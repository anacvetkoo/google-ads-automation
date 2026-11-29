# Avtomatizirana priprava Google Ads kampanj – gRPC in poimenovane cevi

Streamlit aplikacija z vsebino spletne strani in Groq LLM pripravi ključne besede
ter en oglas RSA na skupino. Rezultat je JSON osnutek; kampanje ne objavi v Google Ads.

## Arhitektura in podatki

Brskalnik → Streamlit (`app.py`) → Python odjemalec (`grpc_client.py`) →
lokalni gRPC strežnik (`grpc_server.py`, `127.0.0.1:50051`).
Strežnik uporablja obstoječa `naloga 2/parser.py` in `ai_generator.py` ter iste
Pydantic modele. Kampanja ostane v `st.session_state`, strežnik nima trajnega stanja.
Pretvorbe so v `grpc_mapping.py`. Ohrani strukturo map zaradi uvoza parserja.

| Metoda v `GoogleAdsService` | Tip | Vhod → izhod |
|---|---|---|
| `UstvariOsnutek` | Unary | Nastavitve kampanje → prazen validiran osnutek |
| `PridobiStran` | Unary | URL → strukturirani podatki strani |
| `GenerirajSkupino` | Server streaming | Kontekst → začetno stanje, nato skupina z rezultatom tehničnega pregleda |
| `PreveriSkupino` | Unary | Že ustvarjena skupina → rezultat tehničnega pregleda |
| `IzvoziOsnutek` | Unary | Osnutek → JSON, ime datoteke, MIME tip in število skupin |

Vsaka metoda ima ločena `Request` in `Response` sporočila v `google_ads.proto`.
Strukturirana sporočila vsebujejo nastavitve (ime, cilj, lokacija, jezik, ton,
navodila), stran (URL, datum, naslov, meta opis, jezik, H1–H3, besedilo, povezave),
kontekst (nastavitve, strani, ime skupine, opis, prednosti, navodila), ključne besede
(besedilo, ujemanje, razlog), oglase (URL, poti, naslovi, opisi), skupine in osnutek.
Uporabljajo `string`, vgnezdena sporočila in `repeated`. Transportno stanje vsebuje
`bool poteka`, izvoz pa `int32 stevilo_skupin`; ti polji ne spreminjata modelov ali JSON.

`optional string` loči manjkajoče vrednosti od praznih in ohrani privzete vrednosti.
Kontekstna slovarja in slovarji notranjih povezav uporabljajo `google.protobuf.Struct`.
Odsoten kontekst ostane `None`, prisoten prazen kontekst `{}`. Števila v `Struct`
se prenašajo kot `double`. Odsoten in prazen ponavljajoči seznam sta `[]`.
Obstoječe poslovne validacije še vedno izvaja Pydantic.

### Tehnični pregled prek poimenovane cevi

Po generiranju gRPC strežnik prek `pipe_client.py` pošlje predlog ločenemu procesu
`pipe_server.py` po dvosmerni Windows poimenovani cevi `\\.\pipe\google_ads_validation`.
Strežnik obravnava več zaporednih povezav. Vsaka izmenja en zahtevek in en odgovor.
`pipe_protokol.py` pred JSON v UTF-8 zapiše štiri bajte dolžine v omrežnem vrstnem redu.
Sporočilo je lahko veliko največ 1 MiB. Branje po delih sestavi celotno sporočilo.

Vhod je obstoječi `PredlogSkupine` z imenom, temo, ključnimi besedami (besedilo,
ujemanje, razlog) in oglasom (končni URL, prikazni poti, naslovi, opisi).
Odgovor je JSON oblike `{"ustrezen": true, "napake": []}` ali
`{"ustrezen": false, "napake": ["Podvojen naslov: Poletna ponudba"]}`.
Pregled uporabi shemo predloga za en oglas, 3–15 naslovov, 2–4 opise, omejitve
30/90/15 znakov za naslov/opis/posamezno pot in dovoljene tipe ujemanja.
Omejitev 4–10 ključnih besed uporabi iz sheme generatorja. Podvojene naslove
in ključne besede primerja brez razlik v velikosti črk in odvečnih presledkih.
Dvojnik ključne besede ima tudi isto vrsto ujemanja.

Odjemalec ob manjkajoči ali zasedeni cevi poskusi največ 12-krat. Vzpostavitev,
pošiljanje in branje si delijo 2,5-sekundni rok. Čakajoči I/O se ob izteku prekliče.
gRPC poroča o dostopnosti pregleda s poljem `izveden`. Če pregled ni izveden,
Streamlit prikaže oglas in opozorilo. Gumb »Ponovi tehnični pregled« pošlje že
ustvarjeno skupino s klicem `PreveriSkupino` brez klica Groq.
Rezultati pregledov so shranjeni v seji za prikaz pod posameznim oglasom.

## Namestitev (Windows 11, CMD)

Preverjeno s Python 3.13.0. `requirements.txt` vključuje pywin32 za Windows.
Ukaze izvajaj iz mape `naloga 4`.

```cmd
cd /d "C:\TIDS projekt\google-ads-automation\naloga 4"
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

Če `.venv` že obstaja, preskoči ustvarjanje okolja. Aktivacija ni potrebna.
Če `py` ne najde Pythona, uporabi dejansko pot do interpreterja, v tem okolju:

```cmd
"%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -m venv .venv
```

Obstoječa `.env` ostane nespremenjena. Strežnik potrebuje `GROQ_API_KEY`;
`GROQ_MODEL` je neobvezen (privzeto `openai/gpt-oss-20b`). Ključ ostane na strežniku.

## Generiranje in zagon

Generirani datoteki sta priloženi. Po spremembi `.proto` ju ustvari znova;
`google_ads_pb2.py` in `google_ads_pb2_grpc.py` se ne urejata ročno:

```cmd
.\.venv\Scripts\python.exe -m grpc_tools.protoc -I. --python_out=. --grpc_python_out=. google_ads.proto
```

Prvi terminal CMD

```cmd
cd /d "C:\TIDS projekt\google-ads-automation\naloga 4"
.\.venv\Scripts\python.exe pipe_server.py
```

Drugi terminal CMD

```cmd
cd /d "C:\TIDS projekt\google-ads-automation\naloga 4"
.\.venv\Scripts\python.exe grpc_server.py
```

Tretji terminal CMD

```cmd
cd /d "C:\TIDS projekt\google-ads-automation\naloga 4"
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Odpri `http://localhost:8501`. Procese ustavi s Ctrl+C. gRPC strežnik omogoči
do 100 sekund za zaključek aktivnih zahtevkov.

## Streaming, izvoz in napake

Strežnik najprej pošlje stanje »Generiranje poteka«, nato pokliče obstoječi generator
in opravi tehnični pregled pred pošiljanjem končne skupine. `oneof` loči stanje od rezultata. Streamlit prikaže prejeto
stanje med čakanjem. To ni tok tokenov LLM ali odstotkov napredka.
Rezultat se doda kampanji šele po uspešnem zaključku celotnega toka.

»Pripravi JSON osnutek za prenos« pokliče izvoz; nato se pojavi obstoječi gumb za
prenos JSON. Vsebina in oblikovanje JSON sta enaka prejšnjemu izvozu.
Izvoz je shranjen v seji in se razveljavi po uspešnem dodajanju skupine.
Ponovni izrisi sami ne sprožajo RPC klicev. Napake ohranijo kampanjo in prejšnji izvoz
ter ne prikazujejo občutljivih podrobnosti zunanjih storitev.

Odjemalec uporablja omejitve 10 s za ustvarjanje/izvoz, 50 s za stran in 110 s za
generiranje (do dva obstoječa Groq klica po 45 s in pregled prek cevi). Za samostojen
ponovni pregled gRPC odjemalec uporablja 5 s. Strežnik omeji pridobivanje strani
na 45 s. Ob preklicu že začet sinhroni Groq klic lahko še teče do obstoječe omejitve;
njegov rezultat se zavrže.

## Testi in ročni preizkus

```cmd
.\.venv\Scripts\python.exe -m unittest -v test_pipe test_grpc
.\.venv\Scripts\python.exe -m pip check
```

`test_pipe` uporablja pravo poimenovano cev in ločene strežniške procese. Preveri
veljavne in neveljavne podatke, zaporedne zahteve, velik JSON s šumniki,
nedosegljivost, zakasnjen zagon in proces brez odgovora.
`test_grpc` uporablja pravo lokalno gRPC povezavo, nadomestke za parser in generator
ter Streamlit AppTest. Preveri tudi prikaz napak pregleda in ponovitev brez Groq.

Ročno zaženi vse tri procese.

1. »Ustvari kampanjo«: `UstvariOsnutek` vrne osnutek in aplikacija prikaže nastavitve.
2. Dodaj skupino z javnim URL-jem: `PridobiStran` pridobi vsebino, `GenerirajSkupino`
   pokaže stanje in nato ključne besede, oglas in tehnični pregled.
3. Ustavi samo `pipe_server.py` in dodaj drugo skupino. Po generiranju se oglas prikaže
   z opozorilom o nedosegljivem pregledu. Znova zaženi `pipe_server.py` in pri drugi
   skupini klikni »Ponovi tehnični pregled«. Preveri, da se opozorilo zamenja z
   rezultatom in da je v kampanji še vedno enako število skupin.
4. Pripravi in prenesi JSON. `IzvoziOsnutek` vrne obe skupini v `skupine_oglasov`.
5. Z odprtim `pipe_server.py` v drugem CMD pošlji namerno podvojen naslov brez Groq.

```cmd
.\.venv\Scripts\python.exe -c "from test_pipe import podatki; from pipe_client import preveri_prek_cevi; s = podatki(); s['oglasi'][0]['naslovi'][1] = s['oglasi'][0]['naslovi'][0]; print(preveri_prek_cevi(s))"
```

Za zakasnjen zagon, več zaporednih zahtev in nedelujoč odgovor zaženi `test_pipe`
po zgornjem ukazu. Testi sami zaženejo in ustavijo ločene procese z lastnimi cevmi.

Dejanski preizkus strani in generiranja potrebuje Chromium, internet ter veljaven
Groq ključ z razpoložljivo kvoto; avtomatski testi teh zunanjih storitev ne potrjujejo.
