# Avtomatizirana priprava Google Ads kampanj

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

### Obvestila prek RabbitMQ

Ob uspešnem generiranju nove skupine gRPC strežnik prek `rabbitmq_publisher.py`
objavi dogodek `AD_GROUP_GENERATED` v JSON prek AMQP. Vsebuje UUID dogodka,
tip, čas v UTC, dejansko ime skupine in UUID kampanje. Streamlit ustvari UUID
v seji in ga pošlje kot metapodatek gRPC. Starejši gRPC odjemalci lahko še
vedno generirajo skupine brez metapodatka in brez dogodka. Ponovni izris,
tehnični pregled in izvoz ne sprožijo objave.

Publisher in consumer deklarirata trajno vrsto `google_ads_events`. Privzeti
direct exchange (prazno ime) usmeri sporočilo po imenu vrste. Publisher pošlje
trajno sporočilo in počaka na potrditev brokerja (publisher confirm).
Ob izpadu brokerja skupina ostane uporabna, Streamlit pa prikaže opozorilo o
nepotrjeni objavi. Objava se samodejno ne ponavlja.

`rabbitmq_consumer.py` je samostojen proces s `prefetch_count=1`. Preveri
JSON, sestavi besedilo in ga zapiše v lokalno `obvestila.sqlite3`. Sporočilo
potrdi z `basic_ack` šele po potrditvi zapisa. Ponovno dostavljen UUID ne
ustvari druge vrstice. Neveljavno sporočilo zavrne brez ponovne dostave.
Ob napaki SQLite sporočilo vrne v vrsto in po premoru ponovno vzpostavi
povezavo. Brez consumerja čakajo sporočila v RabbitMQ.

Razdelek »Obvestila o dogodkih« prek `st.fragment(run_every="2s")` samodejno
prebere obdelana obvestila za odprto kampanjo. Prikaže čas v lokalnem pasu
strežnika Streamlit, ime skupine in besedilo. Nova kampanja dobi nov UUID,
tudi če ima enako ime. Osvežitev celotne strani za prikaz obvestil ni potrebna.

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

Zaženi Docker Desktop. Ob prvem zagonu ustvari vsebnik RabbitMQ. Vrati sta
objavljeni samo na lokalnem računalniku.

```cmd
docker run -d --name rabbitmq -p 127.0.0.1:5672:5672 -p 127.0.0.1:15672:15672 -v google-ads-rabbitmq:/var/lib/rabbitmq rabbitmq:4-management
docker exec rabbitmq rabbitmq-diagnostics -q ping
```

Če vsebnik `rabbitmq` že obstaja, ga zaženi z `docker start rabbitmq`.
Upravljalni vmesnik je na `http://localhost:15672` (privzeto `guest` / `guest`).
Privzeti nastavitvi aplikacije sta spodaj. Za prilagoditev ju dodaj v obstoječo
`.env` ali nastavi v terminalih za gRPC strežnik in consumer.

```dotenv
RABBITMQ_URL=amqp://guest:guest@localhost:5672/
RABBITMQ_QUEUE=google_ads_events
```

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
.\.venv\Scripts\python.exe rabbitmq_consumer.py
```

Četrti terminal CMD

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
.\.venv\Scripts\python.exe -m unittest -v test_pipe test_grpc test_rabbitmq
.\.venv\Scripts\python.exe -m pip check
```

Integracijski preizkus z dejanskim RabbitMQ in Chromiumom uporablja začasno
vrsto in bazo ter nadomestke za parser, Groq in tehnični pregled. Pred zagonom
ustavi svoj gRPC strežnik, ker test uporablja vrata 50051.

```cmd
set "TEST_RABBITMQ_BROWSER=1"
.\.venv\Scripts\python.exe -m unittest -v test_rabbitmq_browser
set "TEST_RABBITMQ_BROWSER="
```

`test_pipe` uporablja pravo poimenovano cev in ločene strežniške procese. Preveri
veljavne in neveljavne podatke, zaporedne zahteve, velik JSON s šumniki,
nedosegljivost, zakasnjen zagon in proces brez odgovora.
`test_grpc` uporablja pravo lokalno gRPC povezavo, nadomestke za parser in generator
ter Streamlit AppTest. Preveri tudi prikaz napak pregleda in ponovitev brez Groq.

Ročno zaženi RabbitMQ in vse štiri procese.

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

### Ročni preizkus RabbitMQ

1. Ustvari kampanjo in dodaj skupino z javnim URL-jem. V terminalu consumerja
   preveri izpis prejema in obdelave. V razdelku »Obvestila o dogodkih« preveri
   čas, ime skupine in besedilo.
2. S Ctrl+C ustavi samo consumer. Dodaj dve skupini z različnima imenoma.
   V RabbitMQ Management odpri **Queues and Streams → google_ads_events**.
   Preveri dve čakajoči sporočili v stolpcu **Ready**. Obvestil zanju še ni.
3. V istem terminalu znova zaženi `rabbitmq_consumer.py`. Pusti odprto isto
   stran in počakaj, da se pojavita obe obvestili. Preveri, da je **Ready** 0
   ter da terminal izpiše dva dogodka z različnima ID-jema.
4. V CMD zaženi `docker stop rabbitmq` in dodaj še eno skupino. Prikazati se
   morata skupina in opozorilo o nepotrjeni objavi, brez obvestila za to
   skupino. Z `docker start rabbitmq` obnovi povezavo in dodaj novo skupino.
   Consumer se poveže samodejno.
5. Klikni »Pripravi JSON osnutek za prenos« in preveri, da ponovni izris ni
   ustvaril novih dogodkov. Za ponovljeno dostavo istega ID-ja zaženi
   `test_rabbitmq`, ki isto sporočilo obdela dvakrat in preveri samo eno
   vrstico. Odpri drugo sejo v zasebnem oknu in ustvari istoimensko kampanjo.
   Obvestila prve kampanje se tam ne smejo prikazati.
6. Preveri še gRPC, poimenovano cev in JSON izvoz po korakih v prejšnjem razdelku.
