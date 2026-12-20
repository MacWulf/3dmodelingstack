# Stack3D telepítés

Az ügynöknek elég megadni a letöltött csomagot és a kívánt célt. Például „Telepítsd a Stack3D-t a helyi Codexhez, használd a meglévő modelleket, majd próbáld ki Blenderrel.” A telepítéshez a helyi fájlokhoz és programokhoz hozzáférő ügynök kell.

## Alaprendszer

Windows alatt a kicsomagolt mappából használható az alábbi parancs. A példában a Codex parancssori kliens és a Blender már telepítve van.

~~~powershell
python install.py --home "$HOME/.stack3d" --codex --native
~~~

Python 3.11 vagy újabb kell. A telepítő a gépen elérhető uv-t használja, egyébként a venv és pip eszközöket. Windows alatt az install.ps1 -Codex -Native, Linuxon a sh install.sh is használható. A GPU-s karakterkészítés natív Windowson fut. A Linuxos indító az alaprendszert telepíti. A csomag függőségeinek első telepítéséhez internet kell.

A --codex kapcsoló helyi MCP-bejegyzést hoz létre. Más kliensnél hagyd el. Az ügynök az elkészült plugin/mcp.json fájlból olvassa ki a pontos STDIO parancsot és argumentumokat, vagy telepítse a stack3d-plugin.zip fájlt helyi plugint támogató kliensbe. Egyetlen módot használj. A ZIP az adott gép útvonalait tartalmazza. A kliens újraindítása vagy felhasználói engedélyezés szükséges lehet. A tíz útmutató MCP-n át is elérhető. A böngésző önmagában nem ad helyi futtatási jogosultságot.

A --native kapcsoló Windows alatt a Blenderben létrehoz egy szintetikus tesztmodellt, mozgást illeszt rá, majd ellenőrzi az exportot. Blender nélkül hagyd el. Az alaprendszer tesztje önmagában nem igazol GPU-s generálást.

~~~powershell
$launcher = "$HOME/.stack3d/launch.py"
python -I $launcher doctor
python -I $launcher self-test --native
python -I $launcher paths
~~~

A doctor megmutatja a szabad tárhelyet, az NVIDIA GPU-t, az elérhető végrehajtókat és a hiányzó részeket. A workspace/settings.json tartalmazza a blender, godot, install és unirig útvonalakat. A meglévő telepítésekhez ezeket állítsd be még a projekt létrehozása előtt. A workspace/imports fogadja a képeket és GLB-ket. A workspace/projects őrzi a verziókat. Az UniRig telepítési útvonalában ne legyen vessző.

## Háttérmunka Windowson

Az MCP-kliens bontása nem állítja le a futó munkát. A Windowsos indító a bejelentkezett felhasználó nevében, időzítés nélküli, igény szerinti Feladatütemező-feladatot használ. Nem kér jelszót vagy rendszergazdai jogosultságot; az ideiglenes bejegyzést a munkafolyamat eltávolítja. Ha a gép házirendje nem engedi az indítást, a próba hibaként jelenik meg, nem marad futó állapotban. Újracsatlakozáskor kérd le a get_status állapotot. Ha a munkafolyamat állt le, az eredmények és a napló megmaradnak, de újraindítani csak külön kérésre lehet.

## Karaktergenerálás

Csak a kiválasztott feladathoz szükséges részeket telepítsd. A teljes összeállításra tervezz legalább 100 GiB szabad helyet. A pontos hálózati igény a gyorsítótár tartalmától függ. A paths parancs runtime könyvtárában a README.md tartalmazza a verziókat és a rendszerkövetelményeket. A modellfájlok külön tárolódnak, frissítéskor megmaradnak.

1. Ellenőrizd a GPU illesztőprogramját, a CUDA 12.8 támogatást, a Git, curl, tar, VS 2022 C++ Build Tools, Python 3.12 és Blender elérhetőségét. A kipróbált Blender verzió 5.2.3. A meglévő, megfelelő PixelArtistry telepítés elérési útja a settings.json install mezője. Új telepítéshez vagy a rögzített verziók ellenőrzéséhez futtasd a provision character parancsot. Ez a Windows bootstrap után előellenőrzést végez.
2. UniRighez natív Windows x64, NVIDIA driver, Git és uv kell. A provision unirig külön Python 3.11/CUDA környezetet és ellenőrzött súlyokat telepít. Az unirig mező abszolút Windows-útvonal. Régi WSL-útvonal esetén futtasd újra a provision unirig parancsot; a régi telepítés érintetlen marad.
3. A külön fej animációjának ellenőrzéséhez a godot mezőben add meg a Godot konzolos programot. A másodlagos fizikához előkészített, megbízható Godot 4.8 tesztjelenet szükséges. A physics_projects kulcs alatt minden jelenetazonosítóhoz project (projektmappa), scene (res:// útvonal) és asset (a jelenetben használt GLB abszolút útvonala) tartozik. Az utóbbi fájlnak egyeznie kell az elfogadott modellel.

~~~powershell
python -I $launcher provision character --python (py -3.12 -c "import sys; print(sys.executable)")
python -I $launcher provision unirig
python -I $launcher doctor
~~~

Ha a rendszer egy előfeltételt hiányol, javítsd azt a célgépen és ismételd meg a parancsot. A telepítő nem módosít illesztőprogramot vagy rendszerszintű jogosultságot. A teljes üres gépes telepítés külön ellenőrzést igényel.

## Részletek külön elkészítése

A felhasználó egy mondatban is kérheti a részletes változatot.

> Készíts animálható karaktert a képből. A szemüveget külön tedd rá az arcra. A kezeket a mandzsettával együtt dolgozd ki, majd ellenőrizd az illesztéseket járás közben.

Az ügynök a get_guidance("part-assembly") útmutatóból dolgozhat. Az eredeti képen megkeresi a részleteket, megtartja a kameranézetet, és minden elemhez külön referenciát készít. A program legalább három pontpárból kiszámítja az elhelyezést. A szemüveg rákerül a fejre, a régi kezet pedig a mandzsetta alatt vágja le. Hibás kéz esetén csak a kéz és az összeillesztés ismétlendő. A képkivágásokat, a takarást és a mozgást az ügynök ellenőrzi.

A különálló ruhához a garment elemet és a cloth lépést kérd. A Blender szerkeszthető jelenetet készít, és megméri a rögzített pontok meg a szegély mozgását. A szimuláció a Blender-jelenetben játszható vissza. Godotban külön jelenet kezeli a fizikát.

Az auto beállítás a tervezéskor szabad videomemória alapján választ. A preview gyors próba, a high 25 lépéses, 2048 pixeles textúrázást kér, a production 4096 pixeleset. A telepítés külön ellenőrzése és a modell tényleges futtatása eltérő erőforrásokat igényel. Ha a natív UniRig nem érhető el, a tervező felajánlja a Blender emberalakhoz készült vázát. Az ügynöknek a modellhez kell igazítania az ízületeket. Kifejezett modellválasztás esetén a rendszer jelzi a hiányzó előfeltételeket.

## Automatikus csontpárosítás és fejleválasztás

A beépített járáshoz a Stack3D az ismert, szimmetrikus kétlábú rigeknél az adott csontvázból javasol párosítást; az egybefüggő hálón a nyak körüli vágást is megméri. A get_status visszaadja a jelöltet vagy az okot, amiért kézi ellenőrzés kell. A run_next_step a kellően biztos jelöltet használja, ha nincs explicit bemenet. Egyedi animációhoz külön párosítás kell. Az erősen torzuló vagy mozdulatlan automatikus járást nem lehet elfogadni; ellenőrzött párosítással lehet újrapróbálni. A fej leválasztása után a varratot és az animációt továbbra is ellenőrizzük.

## Modellcsere és karbantartás

A régi helyi TRELLIS.2 telepítés a register-trellis paranccsal vehető át. A helyi komponensleíró formátumát a docs/components.md mutatja. A modell külön környezetében fusson. A regisztráció önmagában nem tölt le súlyokat. A list_components és a plan_workflow után az ügynök az overrides mezőben választhat másik modellt az összehasonlításhoz. A sikeresen értékelt próba után használható a set_default_component. A rollback_component a korábbi választást állítja vissza. A futó projekt rögzített verziót és konfigurációt használ.

~~~powershell
python -I $launcher install-component .\my-model.json
python -I $launcher remove-component my-model
python install.py update
python install.py rollback
python install.py uninstall
~~~

Ezek különálló műveletek. Egyedi telepítési helynél ugyanazt a --home útvonalat add meg minden alkalommal. Frissítés és eltávolítás előtt állítsd le a helyi munkát és zárd be a klienst. Az eltávolítás a telepítő által kezelt programokat érinti, a modelleket és a munkákat meghagyja. A kézzel importált plugint a kliensben külön kell eltávolítani. A ZIP ellenőrzőösszegét megbízható kiadási forrással vesd össze. A csomag belső ellenőrzése sérülés észlelésére szolgál.
