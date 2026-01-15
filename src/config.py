"""
Централизованная конфигурация всех баз данных.

Все credentials в ОДНОМ МЕСТЕ для простоты управления.

Базы данных:
- validation_info (5401) - основная БД системы валидации
- zamer_sys (5419) - внешняя БД с объявлениями Avito
- parts_info (5404) - справочник артикулов
- ebay_the_newestt (5431) - БД с eBay товарами
"""

from dataclasses import dataclass
from enum import Enum


# ============================================================================
# Общие настройки (одинаковы для всех БД)
# ============================================================================

DB_HOST = "81.30.105.134"
DB_USER = "admin"
DB_PASSWORD = "Password123"


# ============================================================================
# Database Configurations
# ============================================================================

@dataclass(frozen=True)
class DatabaseConfig:
    """Конфигурация подключения к БД."""
    host: str
    port: int
    database: str
    user: str
    password: str
    min_size: int = 2
    max_size: int = 5
    command_timeout: int = 60

    def to_dict(self) -> dict:
        """Конвертация в dict для asyncpg."""
        return {
            "host": self.host,
            "port": self.port,
            "database": self.database,
            "user": self.user,
            "password": self.password,
            "min_size": self.min_size,
            "max_size": self.max_size,
            "command_timeout": self.command_timeout,
        }

    @property
    def dsn(self) -> str:
        """PostgreSQL DSN строка (без пароля для логирования)."""
        return f"postgresql://{self.user}@{self.host}:{self.port}/{self.database}"


# ============================================================================
# Конфигурации баз данных
# ============================================================================

# Основная БД системы валидации (image_scraper.*)
VALIDATION_INFO = DatabaseConfig(
    host=DB_HOST,
    port=5401,
    database="ebay_validation_info",
    user=DB_USER,
    password=DB_PASSWORD,
    min_size=2,
    max_size=5,
    command_timeout=60,
)

# БД с объявлениями (validation_results, catalog_listings, articulums)
ZAMER_SYS = DatabaseConfig(
    host=DB_HOST,
    port=5419,
    database="zamer_sys",
    user=DB_USER,
    password=DB_PASSWORD,
    min_size=1,
    max_size=5,
    command_timeout=60,
)

# Справочник артикулов
PARTS_INFO = DatabaseConfig(
    host=DB_HOST,
    port=5404,
    database="parts_info",
    user=DB_USER,
    password=DB_PASSWORD,
    min_size=1,
    max_size=3,
    command_timeout=60,
)

# БД с eBay товарами (items, articles, sellers)
EBAY_THE_NEWESTT = DatabaseConfig(
    host=DB_HOST,
    port=5431,
    database="ebay_the_newestt",
    user=DB_USER,
    password=DB_PASSWORD,
    min_size=2,
    max_size=5,
    command_timeout=60,
)


# ============================================================================
# Worker settings
# ============================================================================

WORKERS_COUNT = 10
HEARTBEAT_TIMEOUT_MINUTES = 5
MAX_TASK_ATTEMPTS = 5


# ============================================================================
# Pre-filtering (арбитраж eBay → Avito)
# ============================================================================

# Процент маржи от цены Avito (0.10 = 10%)
MARGIN_PERCENT = 0.10

# Минимальная маржа в USD (если 10% меньше этой суммы — используется она)
MARGIN_MIN_USD = 20.0

# Формула: max_buy_price = avito_price_usd - MAX(avito_price × MARGIN_PERCENT, MARGIN_MIN_USD)
# Если ebay_price <= max_buy_price — объявление выгодно для арбитража


# ============================================================================
# eBay Price Strategy (pre-filtering)
# ============================================================================


class EbayPriceStrategy(str, Enum):
    """
    Стратегия расчёта цены eBay для pre-filtering.

    MIN — минимальная цена (консервативно, больше объявлений пройдёт)
    AVG — средняя цена (средний подход)
    DYNAMIC — средняя + процент сверху (агрессивно, строже фильтрация)
    """
    MIN = "min"
    AVG = "avg"
    DYNAMIC = "dynamic"


# Стратегия расчёта цены eBay по умолчанию
EBAY_PRICE_STRATEGY: EbayPriceStrategy = EbayPriceStrategy.MIN

# Абсолютный минимум цены (убираем мусор < этого значения)
EBAY_MIN_VALID_PRICE: float = 1.0

# Процент для стратегии dynamic: AVG × (1 + X/100)
# Например: 20.0 означает AVG × 1.20
EBAY_DYNAMIC_THRESHOLD_PERCENT: float = 20.0


# ============================================================================
# Батчевая загрузка из БД
# ============================================================================

# Количество артикулов в одном батче
# Оптимально 20-30 для PostgreSQL (не слишком мелко, не слишком крупно)
DB_BATCH_SIZE: int = 25

# Максимум параллельных батчей (ограничивает нагрузку на БД)
# При 5 батчах × 3 БД = 15 параллельных соединений максимум
DB_MAX_CONCURRENT_BATCHES: int = 5

# Лимит объявлений на артикул (0 = без лимита)
# Ограничивает количество парсимых объявлений для экономии ресурсов
MAX_LISTINGS_PER_ARTICULUM: int = 15


# ============================================================================
# Agent 1 Configuration (классификация Qwen)
# ============================================================================

# Семафор: сколько артикулов обрабатываем параллельно
AGENT1_SEMAPHORE: int = 3

# Лимиты на вызов модели
# Лимит модели 32768 токенов. 1 фото ≈ 400 токенов после сжатия.
# SiliconFlow имеет серверный таймаут ~60 сек, поэтому ограничиваем размер
AGENT1_MAX_IMAGES_PER_CALL: int = 30     # Максимум фото за один вызов
AGENT1_MAX_LISTINGS_PER_CALL: int = 30   # Максимум объявлений за вызов
AGENT1_MAX_IMAGES_PER_LISTING: int = 3   # Максимум фото от одного объявления

# Эталонные фото (для 2.14)
AGENT1_MIN_REFERENCE_PHOTOS: int = 1
AGENT1_MAX_REFERENCE_PHOTOS: int = 10

# Пороги
AGENT1_MIN_ORIGINAL_COUNT: int = 5  # Минимум оригиналов для успешной проверки

# VLM API (OpenAI-совместимый провайдер)
# Текущий: OpenRouter с Qwen2.5-VL-72B
# Альтернатива: SiliconFlow (60 сек таймаут на сервере)
VLM_API_KEY: str = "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"
VLM_BASE_URL: str = "https://openrouter.ai/api/v1"
AGENT1_MODEL: str = "qwen/qwen-2.5-vl-72b-instruct"

# Параметры модели
AGENT1_TEMPERATURE: float = 0.2
AGENT1_MAX_TOKENS: int = 10000  # Лимит модели 32768, оставляем место для промпта
AGENT1_TOP_P: float = 0.9
AGENT1_TIMEOUT: int = 300  # секунды

# Сжатие изображений перед отправкой в API
AGENT1_IMAGE_MAX_SIZE: int = 600  # Максимальный размер стороны (пиксели)
AGENT1_IMAGE_QUALITY: int = 85    # Качество JPEG (1-100)

# Retry политика
AGENT1_RETRY_COUNT: int = 0
AGENT1_RETRY_BASE_DELAY: float = 5.0  # секунды
AGENT1_DB_RETRY_COUNT: int = 3
AGENT1_DB_RETRY_BASE_DELAY: float = 1.0  # секунды

# Логирование
AGENT1_SAVE_RAW_RESPONSE: bool = True  # Сохранять сырой ответ модели в БД

# ============================================================================
# Agent 1 Keyword Filter (предварительная фильтрация по тексту)
# ============================================================================

# Включить/выключить keyword-фильтр
AGENT1_KEYWORD_FILTER_ENABLED: bool = True

# Русские ключевые слова (100% уверенные + спорные)
AGENT1_KEYWORDS_RU: list[str] = [
    # Прямое указание на неоригинал
    "не оригинал",
    "неоригинал",
    "подделка",
    "копия",
    "реплика",
    # Состояние (б/у, дефекты)
    "б/у",
    "бу",
    "б.у.",
    "б у",
    "сломан",
    "битый",
    "дефект",
    "неисправ",
    # Спорные (включены по запросу)
    "аналог",
    "китай",
]

# Английские ключевые слова
AGENT1_KEYWORDS_EN: list[str] = [
    "used",
    "broken",
    "fake",
    "replica",
    "aftermarket",
    "refurbished",
    "defect",
    "china",
]


# ============================================================================
# Web Search Configuration (Serper API)
# ============================================================================

# API ключ Serper
SERPER_API_KEY: str = "8793c058bbb23f3d7083d4bb5a7b517daa7af812"

# Параллельные запросы к Serper API
SERPER_SEMAPHORE: int = 5

# Количество результатов на запрос
SERPER_NUM_RESULTS: int = 20

# Геолокация и язык
SERPER_GL: str = "us"  # США
SERPER_HL: str = "en"  # Английский

# Таймауты
WEB_SEARCH_ARTICLE_TIMEOUT: int = 300  # секунд на артикул
WEB_SEARCH_LOCK_TIMEOUT: int = 310     # таймаут для lock (чуть больше)

# Retry политика для Serper
SERPER_RETRY_COUNT: int = 3
SERPER_RETRY_BASE_DELAY: float = 2.0  # секунды

# ============================================================================
# Domain Filtering Configuration
# ============================================================================

# Режимы фильтрации
DOMAIN_FILTER_USE_BLOCKLIST: bool = True
DOMAIN_FILTER_USE_ALLOWLIST: bool = False

# Blocklist — китайские маркетплейсы и ненадёжные источники
DOMAIN_BLOCKLIST: list[str] = [
    "ebay",
    "0086parts",
    "123spareparts",
    "2407",
    "4-tecperformance",
    "48telco",
    "4wdindustries",
    "4xpro",
    "5.153.250.144",
    "5150motorsport",
    "518expos",
    "5startuning",
    "63designchile",
    "6qrestaurant",
    "7zap",
    "a-premium",
    "a.ubuy",
    "abcspecialist",
    "ableammo",
    "ablsales",
    "absv-briefmarke",
    "academiaangolaasia",
    "accio",
    "acervochicoscience",
    "acpt",
    "actionmachineinc",
    "adamsbuildingsupply",
    "advancedfactors",
    "aelwenautoparts.en.made-in-china",
    "aerosus",
    "aforios",
    "afs",
    "afsupply",
    "aftermarket.zf",
    "agenciaforever",
    "ahshabani",
    "ai.mit",
    "air-suspension-parts",
    "air-suspensionparts",
    "aircomponents",
    "aircraftspruce",
    "airsuspension-parts",
    "airsuspensioncarparts",
    "airsuspensionride",
    "airsuspensionstruts",
    "aixautotech",
    "ajavang",
    "ajmautoparts",
    "ak24parts",
    "akasakaprince",
    "alafraanmotors",
    "alassalicare",
    "alconkits",
    "alfa-locker",
    "alibaba",
    "aliciaclaros",
    "aliexpress",
    "aljaba",
    "allegro",
    "alliedautoonline",
    "allmagautoparts",
    "alnsu",
    "alvadi",
    "amazon",
    "amazon.com",
    "amcarparts",
    "americancvstore",
    "amiscocontract",
    "anandham",
    "aosdates",
    "apartmentrentalnearme",
    "apexdentz",
    "aplus-automotive",
    "aplusinc",
    "apm",
    "apps.rockvalleycollege",
    "aquamistskincare",
    "arcossifnos",
    "arnoldclarkautoparts",
    "arnoplast",
    "arquitainer",
    "arsi",
    "ascautoelectric",
    "asiatechjsc",
    "asiautos",
    "asitismarketing",
    "aston1936",
    "astrologersangeetaojha",
    "astroresearch",
    "atbparts",
    "athensfoodsteps",
    "atlantaoa",
    "atozautopartsindia",
    "atrobushing",
    "attackingtheclockracing",
    "atticmarket",
    "atvpc",
    "au.maxpeedingrods",
    "auctionjo",
    "audioledcar",
    "audis4parts",
    "audiworld",
    "auto-data",
    "auto-doc",
    "auto-electric",
    "auto24",
    "autoairconparts",
    "autobutik",
    "autodetective",
    "autodily-pema",
    "autodoc",
    "autodoc24",
    "autodztech",
    "autoguide",
    "autohausaz",
    "autoline",
    "autoline-arabic",
    "automaniac",
    "automobilus",
    "automoli",
    "automotive",
    "autoparts-az",
    "autoparts.beforward",
    "autopartsdnr",
    "autopartspro",
    "autopartsway",
    "autoref",
    "autoreservejaguar",
    "autoroundparts",
    "autoserenaocasion",
    "autostores",
    "autotech24",
    "autotek",
    "autotruck42",
    "autovaux",
    "autozone",
    "auva",
    "avanca",
    "avaruosad",
    "avis-conso",
    "awesomemovers",
    "azaleiapodaarvores",
    "b-parts",
    "b2b",
    "b2bcolombia",
    "b2if",
    "b2lservicos",
    "bacara",
    "bacdive.dsmz",
    "badgermountaine",
    "baha",
    "bandoftechies",
    "banggood",
    "bannerengineering",
    "bannerrec",
    "barbabos.ubuy",
    "bartog",
    "bavarian",
    "bazar",
    "bbmart.en.made-in-china",
    "bdloriginalltd",
    "beelinespares",
    "benzworld",
    "bermuda.ubuy",
    "berniagaemas",
    "berowrasustainability",
    "best-excavator-parts.en.made-in-china",
    "bestmehandiartistindelhi",
    "bestparts",
    "bestpartstore",
    "bestshotsport",
    "bestsled",
    "betaautoparts",
    "betheme.gotz",
    "bhmarine",
    "bidplus.gem",
    "biggred",
    "biharstatebarcouncil",
    "bimmernetwork",
    "binae",
    "bldpharm",
    "blimfirm",
    "blindblokes",
    "blueskymobiledetailing",
    "bmiparts",
    "bms-racing",
    "bnsf",
    "boat-parts",
    "bobsmithscommercialcleaning",
    "boigevis",
    "bonanza",
    "boodmo",
    "boost77.en.made-in-china",
    "boschmotor",
    "bossgoo",
    "botiflay",
    "boussole-en-forez",
    "bpi.ebasicpower",
    "brakebook",
    "brickfinder",
    "brickset",
    "britcar",
    "british4wd",
    "britishlandroverparts",
    "britishparts",
    "broxtuning",
    "brp.d-x",
    "brumm",
    "brunei.desertcart",
    "bts24",
    "buenmar",
    "bufeeters",
    "buffelsfontein",
    "bula-living",
    "bumpershopuk",
    "burkhart-engineering",
    "business.walmart",
    "buyautoparts",
    "buybrakes",
    "buycarparts",
    "buyvehicleparts",
    "bvv",
    "bwhytruckparts",
    "camionsupermarket",
    "campusify",
    "can-amforum",
    "canadiantire",
    "canadianusedautoparts",
    "canampartsguy",
    "capoeiramonterey",
    "car-mod",
    "car-parts",
    "caranddriver",
    "carbody",
    "carcraftindia",
    "cardrivetrain",
    "carfolio",
    "carkart",
    "carousell",
    "carpartstore",
    "carpartstuning",
    "carproff",
    "carrottoptuning",
    "cars245",
    "carsbits",
    "carspartsauto",
    "carspecs",
    "carsteering",
    "cartoolshop",
    "carvin-info",
    "catalog.febest",
    "catalog.te-co",
    "catalog.tecalliance",
    "cdn.autopartsway",
    "cdn.bma",
    "cdn.cse",
    "cdnmedia.endeavorsuite",
    "cdwtps",
    "cellsignal",
    "cesastreetart",
    "cesion-autoparts",
    "cfhngo",
    "champooselected",
    "checkpoint",
    "chhanson",
    "cinaautoparts",
    "cirrus-rcfk",
    "classic",
    "clevelandplumbing",
    "clickableautomotive",
    "clinicadentalrociomontero",
    "clubtouareg",
    "cnideer.en.made-in-china",
    "code24",
    "codedflo",
    "colinmannschool",
    "comebichos",
    "commonrailinjectors",
    "comprasexpress",
    "conrad",
    "console.caron",
    "coolant-hoses-w-bottle.hd-parts",
    "coolbe",
    "copyexpress",
    "cornicheplaza",
    "cowtotal",
    "craigtrow",
    "cranchi",
    "crossfitdinslaken",
    "crvownersclub",
    "cwwda",
    "cybex",
    "cyhwh",
    "cymax",
    "czesci.lr",
    "dailyecom",
    "dailyjammujottings",
    "daithanhtinphat",
    "daniellegoldband",
    "daraz",
    "daretodreamauto",
    "darigalahouse",
    "darksidedevelopments",
    "darulsalaf",
    "das-gut",
    "davidl1169.sg-host",
    "davids",
    "daytonparts",
    "dazebaonews",
    "dcchemicals",
    "dd-tuning",
    "deguns",
    "degustacja",
    "deltaprefabbricati",
    "dencodiesel",
    "denniskirk",
    "depannagessukru",
    "desertcart",
    "design911",
    "detali",
    "dfwmts",
    "dgisupply",
    "dhgate",
    "didmena.e4auto",
    "dieselpieza",
    "digimarconworld",
    "dignityinnovations",
    "digrigpowersports",
    "diroffroad",
    "discountstarterandalternator",
    "distantxtremes",
    "diversityengines",
    "dmg.ux",
    "dmweb",
    "dolphincatalogue",
    "dootalk",
    "dpl",
    "drakefield",
    "drapertools",
    "draregianealmeida",
    "draw-tite",
    "drhandel",
    "drive",
    "drivelinetransmission",
    "driveshaft-services",
    "driveshaftparts",
    "drmower",
    "dubuy",
    "dukelocks",
    "dunhamssports",
    "durable",
    "durothane",
    "earningroad",
    "eastcoastgearsupply",
    "ebsracing",
    "eccppautoparts",
    "ecer",
    "ecoparts",
    "edgespareparts",
    "edis-geruestbau",
    "educationphd.fisppa.unipd",
    "efixify",
    "em.muni",
    "emc24",
    "emex",
    "emg",
    "emilyreecesellsnorthga",
    "empiretuning",
    "emproservis",
    "emscarparts",
    "emtw",
    "en.aliradar",
    "en.autospares",
    "en.gforceparts",
    "en.ridex",
    "en.wikipedia",
    "energizedengines",
    "energycymru",
    "engineteam",
    "enlaceturistico",
    "entermotor",
    "epiperformance",
    "equipmentjournal",
    "es.parts5",
    "es.peter-keys",
    "estruturalsaude",
    "ethicalgranite",
    "etkbmw",
    "etsauto",
    "etsy",
    "eur.vevor",
    "euroautopartsdepot",
    "eurocarkeyshop",
    "eurooptic",
    "europaparts",
    "europart",
    "europarts360",
    "europarts4less",
    "europeweedshop",
    "eurosporttuning",
    "eurostocks",
    "euspares",
    "everywatch",
    "evo",
    "evolvetechindia",
    "executivesoundsolutions",
    "exeedplaybook",
    "exep",
    "exhibitorsearch.messefrankfurt",
    "eximpedia",
    "eximtradedata",
    "exist",
    "extremepropulsion",
    "f15.bimmerpost",
    "faberflags",
    "facebook",
    "falconturbos",
    "famaga",
    "fanchantsparts",
    "fasciatrainingacademy",
    "fastabiqsehat",
    "fatoumatazahara",
    "fbdrilling",
    "fcsprakplug.en.made-in-china",
    "febest",
    "felendo",
    "felgeo",
    "ferndalenailsbar",
    "ferreiraaco",
    "festima",
    "festo",
    "fiathletisme",
    "financialsam.uri",
    "finditparts",
    "finishsystems",
    "finsmiths",
    "fire.lacounty",
    "fixmyservice",
    "fixmytoys",
    "fixparts-online",
    "fjcruiserforums",
    "fjyoubisheng.en.made-in-china",
    "flarestore-eg",
    "fleetandauto",
    "fleetpride",
    "flipautoparts",
    "floridatorqueconverters",
    "flowervalleyschool",
    "flyingspares",
    "formanet-tn",
    "forum.ih8mud",
    "forum.replica-watch",
    "forums.ross-tech",
    "fox-lake-il.dsdumpsters",
    "fpkgroup-eg",
    "fpsocial",
    "fredauto",
    "fritz-rode",
    "fruugo",
    "fruugonorge",
    "fruugoschweiz",
    "ftp.gforceparts",
    "gabparts",
    "galilole",
    "galleryofguns",
    "garancyturbos",
    "gbetech",
    "gdxparts",
    "gear-racks",
    "gemsautocraft",
    "generaljapan",
    "genparts",
    "genuinemotors",
    "germanautoparts",
    "germaxparts.en.made-in-china",
    "giantautopart",
    "gigatools",
    "gilgharda",
    "gimatic",
    "gjfautoparts.en.made-in-china",
    "globalsources",
    "globaltestsupply",
    "go4worldbusiness",
    "goldammer",
    "goldsupplier",
    "goodiesprovision",
    "gorillamoves",
    "gosouthernhardware",
    "greenpartstore",
    "greenrisedigital",
    "greenstonerenos",
    "grijana",
    "gritrsports",
    "gsfcarparts",
    "gtechteam",
    "guam.ubuy",
    "guangzhoubojian.en.made-in-china",
    "gubruautoparts",
    "gulfvalue",
    "gumotorsport",
    "gumtree",
    "gwaautoparts",
    "gzberlin.en.made-in-china",
    "gztruck",
    "h5.lazada",
    "hajverysanitary",
    "hanchitrade",
    "hangkaimotor",
    "hansautoparts",
    "happycar",
    "harfington",
    "harmony-china",
    "harnessbike",
    "harryseuro",
    "hausoftools",
    "hbtushun",
    "hbzhirui.en.made-in-china",
    "hebei-yuany.en.made-in-china",
    "hellermanntyton",
    "hellolandbank",
    "heradas",
    "heritagepartscentre",
    "hi-autoparts",
    "hi.bossgoo",
    "hifftechnologies",
    "highlifter",
    "hitchrite",
    "hk.mfans2",
    "hkmdc",
    "hoffmanmfg",
    "homecitydoors",
    "homedepot",
    "hoonsworkshop",
    "houmaassembly",
    "hp-clinics",
    "hubbell",
    "hubbellcdn",
    "huggingface",
    "huhandle",
    "huizhouruize.en.made-in-china",
    "hurawalhi",
    "hyfast",
    "i-gbs",
    "ikdtechnologies",
    "ilechng",
    "images.webfronts",
    "imhsedu",
    "immunizex",
    "impexautodijelovi",
    "import-export-vietnam",
    "importapart",
    "indiamart",
    "injector",
    "inspection.media",
    "instagram",
    "intechautomations",
    "intercarz",
    "investmentbank.kotak",
    "investor.distributionsolutionsgroup",
    "investors.quantum",
    "ir.nayax",
    "ir.vsecorp",
    "ir.wabteccorp",
    "irishautoparts",
    "irl.grandado",
    "iru",
    "istdiego",
    "it.scribd",
    "jaad",
    "jacksonvillepowersports",
    "japanese4x4parts",
    "jcdl-turbo.en.made-in-china",
    "jdgor",
    "jeendapower",
    "jegs",
    "jehmcapitalsolutions",
    "jesuspaintingdrywall",
    "jetleadsautoparts",
    "jewelry.ha",
    "jfsousela",
    "jgbautoparts",
    "jiayunhua.en.made-in-china",
    "jichengpart.en.made-in-china",
    "jiexingasket.en.made-in-china",
    "jkautomotive",
    "jnp",
    "jonyautoparts",
    "joom",
    "josnoemedical",
    "junchengauto",
    "jupenchina.en.made-in-china",
    "jwboon",
    "karparts360",
    "katalog.rotinger",
    "kaz-ayrgoe",
    "kemimoto",
    "kermatdi",
    "kfm-motorraeder",
    "kickerschule",
    "kimpex",
    "kimpiris",
    "kingspay",
    "klimexaircond",
    "kod",
    "komplektparts",
    "kr.made-in-china",
    "krazycaterpillar",
    "lake-villa-il.dsdumpsters",
    "landroverforums",
    "landypart",
    "lanro",
    "lapepirkanmaa",
    "lazada",
    "lbu-credit-finance",
    "lcjiujiujiayi",
    "leadgen",
    "leadingauto.en.made-in-china",
    "leadingautoparts",
    "leadturbo",
    "leatherforbusiness",
    "leopoldoadvogados",
    "lepaystchad",
    "lesker",
    "letao",
    "lgccuae",
    "lgcstandards",
    "liberia.ubuy",
    "library.rvusa",
    "library.ur",
    "lightingsupply",
    "lincoln.history.idaho",
    "lisaautoparts",
    "longboao",
    "lordco",
    "louisianeacadie",
    "lovetoner",
    "lr-parts",
    "lrbritishparts",
    "lrsoffroadparts",
    "luft-meister",
    "luyenthibedu",
    "lytianyi001.en.made-in-china",
    "m.airsuspension-parts",
    "m.bidbuy",
    "m.cncest",
    "m.facebook",
    "m.hangkaimotor",
    "m.hklock",
    "m.made-in-china",
    "m.parts5",
    "m.roller-ball-bearing",
    "macanforum",
    "machter",
    "made-in-china",
    "madefensejuridique",
    "mail.carmarka",
    "mailweight",
    "majeskiartstudio",
    "maldives.desertcart",
    "manerparts",
    "mangalshrimotors",
    "manomano",
    "manpowerly",
    "marbellahostel",
    "margaretvillebarn",
    "mariaraabe",
    "marketbook",
    "marktplaats",
    "marmotorsport",
    "marsperformance",
    "mashimarho",
    "masmiranda",
    "masuma",
    "matadorbv",
    "mati-powersports",
    "matthewgurrola",
    "mauritius.desertcart",
    "maxpeedingrods",
    "maxwellcatering",
    "mbmsolutionsinc",
    "mbworld",
    "mbzparts",
    "mediawallsni",
    "meetings.ausa",
    "megashopjapan",
    "meishugearbox.en.made-in-china",
    "memuruz",
    "menacashback",
    "mepro",
    "mercedes-benz-worldzz.blogspot",
    "merrigum",
    "metavparts",
    "metehancan",
    "metelligroup",
    "micksgarage",
    "midland-midco",
    "midyear.aza",
    "mikaelochjenny",
    "milautoparts",
    "minif56",
    "minitorque",
    "minoxsrl",
    "mkautobreakers",
    "mlperformanceusa",
    "mlreng",
    "mm.made-in-china",
    "mnenia",
    "modapenochao",
    "moddedeuros",
    "monsterpartsclub",
    "montenegromarinesurveys",
    "montreal.spokenweb",
    "mothercarehostel",
    "motion",
    "moto-start",
    "motomarine",
    "motor-doctor",
    "motorgenic",
    "motortec",
    "motorzone",
    "mrosupply",
    "msparts",
    "muchboost",
    "mvaspares",
    "myautoparts",
    "mybeauvais",
    "mybuildingkart",
    "myfitmealsindia",
    "mymotorlist",
    "mymotorworld",
    "myvoterstatus",
    "nal.usda",
    "nanjingido.en.made-in-china",
    "napacanada",
    "narmadamotors",
    "nashville",
    "navigatepa",
    "navix",
    "nbflying.en.made-in-china",
    "nbzxot",
    "ne.fapam",
    "nembutalkaufen",
    "newdelhidentalclinic",
    "newkitchenequipments",
    "newparts",
    "news",
    "newvehicleparts",
    "nibdautoparts",
    "nicolasjouas",
    "nicos-shrimps",
    "nmconline",
    "nomerodin",
    "northernsledparts",
    "northumbria",
    "nourrirsavitalite",
    "npfpolyfilms",
    "ns1.otantikkuwait",
    "nuopeiparts",
    "nutriconnection",
    "nwrentalstores",
    "ohiopowertool",
    "omijewelry",
    "onbuy",
    "onedirectfit",
    "onlinecarparts",
    "opsholders",
    "opt.lexet",
    "orangecoregroup",
    "orientalqualityfood",
    "origine-pieces-auto",
    "osc.ny",
    "outboardparts",
    "outboardpartschina",
    "oztd",
    "p38spares",
    "pandasugar",
    "pandiyanagency",
    "panels.sufitravelandtours",
    "partayoza",
    "parts-wise",
    "parts.adrenalinecycles",
    "parts.theslshop",
    "parts24kh",
    "partsboss",
    "partsengine",
    "partsgeek",
    "partshawk",
    "partsinmotion",
    "partslinkent",
    "partslz.en.made-in-china",
    "partsmost",
    "partsnspare",
    "partsonclick",
    "partstown",
    "partszone",
    "partxl",
    "partzbiz",
    "partzforless",
    "paymax",
    "pdbj",
    "people.csail.mit",
    "peptide",
    "perfectmoto",
    "performanceautoparts",
    "perthcaremaxicabs",
    "pfeuffer",
    "phutunglexus",
    "picclick",
    "pieceseconomiques",
    "pieseauto",
    "pilatesstudiopriscilla",
    "pinterest",
    "pioneerauto",
    "piratemx",
    "plenty",
    "polyurethan",
    "porkipine",
    "porza",
    "poseidonmarine",
    "powersteeringrack",
    "powerstop",
    "ppmarket",
    "prachidha",
    "prasco",
    "precisionautooutlet",
    "precisionoptical",
    "prestigeautomotiveparts",
    "priscochem",
    "privacy.we-conect",
    "products.gimatic-china",
    "projects.coned.ncsu",
    "propridemarine",
    "prorun-bearing",
    "provenperformancestore",
    "psbushings",
    "pt.scribd",
    "qiognacaihomes",
    "quad-logic",
    "quaro",
    "quirkparts",
    "qytauto",
    "racegerman",
    "raceorly",
    "radio-furor",
    "raftingtara",
    "rangerover6.tripod",
    "rangerovers",
    "rastreabem",
    "rav4world",
    "ravecommercial",
    "rcvp",
    "realbassparts",
    "reddit",
    "reitverein-vreden",
    "rennauto",
    "reract",
    "restauto",
    "revco",
    "reynoldsonline",
    "rg-gmbh",
    "ricelake",
    "riderz-shop",
    "riflesstore",
    "rightwayautoparts",
    "ringwood-il.dsdumpsters",
    "rinoparts",
    "ritchiefount",
    "riversidepartsonline",
    "riw",
    "rizhengdaauto.en.made-in-china",
    "rjelectricalcommunication",
    "rmparts",
    "roadfit.en.made-in-china",
    "robertpridmoreroofing",
    "rocharetrievers",
    "rockauto",
    "rostockauto",
    "rspsupply",
    "rtd-motorsports",
    "ruletheworld.tamilheritage",
    "runautoparts",
    "s204.q4cdn",
    "s3.dualstack.us-east-2.amazonaws",
    "s3.smu",
    "s3.us-west-1.amazonaws",
    "safetysourcellc",
    "sakyantbangphra",
    "salieeventos",
    "salparts",
    "saryagrup",
    "sautvs",
    "scalesgalore",
    "scalesplus",
    "schmiedmann",
    "sciencepowerbd",
    "scribd",
    "se",
    "sea-agri",
    "seair",
    "seasierra",
    "sec",
    "seedstest",
    "senpautoparts.en.made-in-china",
    "sharemobile",
    "shelpstowingnm",
    "sheriffcarpet",
    "shockwarehouse",
    "shop.airbag",
    "shop.awawdeh",
    "shop.badagoni",
    "shop.cruiserparts",
    "shop.euroimpex",
    "shop.phessio",
    "shop4allparts",
    "shopdap",
    "shopee",
    "shoprayssportandcycle",
    "shrautoparts",
    "shumatt",
    "siart",
    "siberianbushing",
    "sigmaaldrich",
    "simonbrand",
    "sixity",
    "size",
    "sjwzcn",
    "skarab",
    "skidoooutlet",
    "skv",
    "skwatches",
    "smaroadsafety",
    "smarterimports",
    "smartmail.nae",
    "smartmilesusa",
    "smartpoint",
    "snapklik",
    "snowandmud",
    "socalpowersports",
    "solareclipseinc",
    "solutechcorporate",
    "sonicempire",
    "soonparts",
    "sooperclean",
    "southmarineparts",
    "spanish.globalsources",
    "sparepartstore24",
    "spareto",
    "sparkplugs",
    "spectromatic",
    "speedtrailtorque",
    "sportfis",
    "spring-loaded",
    "ssangyongautoparts.blogspot",
    "stage8.signeda",
    "staging.keystoaddis",
    "stanmore4wd",
    "startupkitchen",
    "static.martin-eng",
    "static.nhtsa",
    "stellox",
    "sthirx",
    "stonesofvenicetour",
    "stopconversionpractices",
    "store.kinugawaturbosystems",
    "store.shopping.yahoo",
    "storeafric",
    "strobelssupply",
    "strykerlandrovers",
    "sts",
    "studiovandenakker",
    "sucpacautoparts.en.made-in-china",
    "suitsindia",
    "sun-source",
    "sunflowerparts.en.made-in-china",
    "sunstate",
    "super-parts",
    "superrooter",
    "suspension-part",
    "suspensionairspring",
    "swagenciadigital",
    "swedespeed",
    "swiatregeneracji",
    "swimuphotel",
    "sydneytools",
    "taizetallinn",
    "tapered-rollerbearing",
    "tarostrade",
    "teamcc",
    "techart",
    "techmasterairsuspension",
    "techno-tek",
    "teile",
    "teknorot",
    "teluguwishesh",
    "temu",
    "teparts",
    "tetrosylexpress",
    "tftoffroad",
    "thatmusicmag",
    "theallglitters",
    "theautobyte",
    "thebutterflyprojectnow",
    "thediran",
    "theflhometeam",
    "thehopefoundationlucknow",
    "theofficebaratl",
    "theroverspot",
    "thestalkingdirectory",
    "thetradevision",
    "thewrenchmonkey",
    "thinkethnic",
    "thisnation",
    "tibao",
    "ticaretusoft",
    "tiktok",
    "tirshop",
    "tmcarparts.en.made-in-china",
    "tobefast",
    "tohatsu",
    "toilets",
    "tojo4wdcentre",
    "tokopedia",
    "tokyotoms",
    "tongliap",
    "topeuromachine",
    "topparts",
    "topsistemi",
    "tosshin",
    "toyota-4runner",
    "toyotanation",
    "tr.bossgoo",
    "tradevehicleparts",
    "tradewheel",
    "transparency.baally",
    "tripleseven-na",
    "tro-nik",
    "truck1",
    "truck1-us",
    "truckaxle.en.made-in-china",
    "truckparts1919",
    "trucks.autodoc",
    "trueledgerconsulting",
    "trustfinelite",
    "tsis",
    "ttforum",
    "turbobits",
    "turbochargersdirect",
    "turborebuild",
    "tvorita",
    "tyga-performance",
    "u-buy",
    "uaerangeroverparts",
    "ubuy",
    "uk.vicedeal",
    "uline",
    "umbrellaworkshop",
    "unicohstech",
    "unitag",
    "upgrademycar",
    "urotuning",
    "usa.onesea",
    "usedautopartsyouneed",
    "usedparts.mercedes-benz",
    "usegitimdanismanlik",
    "usitc",
    "uspartone",
    "uspmotorsports",
    "utahmed",
    "vagparts",
    "valvebody",
    "vanos-bmw",
    "varusok",
    "vasantmotors",
    "vatgroup",
    "vdladelaide",
    "vehiclepartsoem",
    "venetian-village-il.dsdumpsters",
    "vi.made-in-china",
    "viamoto",
    "vipcycle",
    "vipps",
    "vitesse-ltd",
    "viva-lavanda",
    "vjziegler-acevedo",
    "volvoclub",
    "volza",
    "vulkannyy.goodvery",
    "waffles-house-menu",
    "walmart",
    "warmtechlab",
    "warrantykillerperformance",
    "watchcharts",
    "watchcollectinglifestyle",
    "watersportparadise",
    "wdpart",
    "webapp.ptsindia",
    "webautoparts",
    "websolarsp",
    "welassessoria",
    "wemoto",
    "werfen",
    "wholesalecarparts",
    "wholesalemarine",
    "wholesalepartsexpress",
    "whykaren",
    "wiha",
    "williamdelima",
    "williselectrical",
    "windingroad",
    "winhere",
    "winparts",
    "wireandcableyourway",
    "wish",
    "wisniewski",
    "wiztechglobal",
    "womensreproduction",
    "workzoneauto",
    "worldwidecoachparts",
    "wortox",
    "woxparts",
    "wtpromo",
    "ww.migakey",
    "www1.journaldemontreal",
    "www3.rockauto",
    "x-ph",
    "x-roads",
    "x3.xbimmers",
    "xdalys",
    "xenonit",
    "xenonled",
    "xiangfengautoparts.en.made-in-china",
    "xn--80abdxm6c",
    "xparts",
    "xpressparts",
    "yatrasamadhan",
    "yearnparts",
    "yibaiauto.en.made-in-china",
    "yinron",
    "yumpu",
    "zambiaexpress",
    "zap-ros",
    "zapfybrasil",
    "zerodust",
    "zhongyuauto.en.made-in-china",
    "zoneparts",
    "zoopark.unaab",
    "zowoparts",
    "zpyyh",
    "zweimassenschwungrad",
]

# Allowlist — надёжные источники OEM (пустой = пропускать всё)
DOMAIN_ALLOWLIST: list[str] = []

# Приоритетные домены (влияют на порядок скрейпинга)
PRIORITY_DOMAINS: list[str] = [
    "partzilla",
    "boats",
]

# ============================================================================
# Aftermarket Patterns (regex для фильтрации)
# ============================================================================

AFTERMARKET_PATTERNS: list[str] = [
    # Прямое указание
    r"\baftermarket\b",
    r"\bnon[-\s]?oem\b",
    # Замена OEM
    r"\bcompatible\s+with\b",
    r"\breplaces\s+oem\b",
    r"\boem\s+replacement\b",
    # Китай/Опт
    r"\bchina\s+factory\b",
    r"\bfactory\s+direct\b",
    r"\bfob\s+price\b",
    r"\bmoq\b",
    # Б/У
    r"\bused\s+(part|oem|genuine)\b",
    r"\brefurbished\b",
    r"\breconditioned\b",
    # Бренды aftermarket
    r"\bfebi\s*bilstein\b",
    r"\bmeyle\b",
    r"\bswag\b",
    r"\btopran\b",
    r"\bvaico\b",
]


# ============================================================================
# Scrapfly Configuration (AI Extraction)
# ============================================================================

# API ключ Scrapfly
SCRAPFLY_API_KEY: str = "scp-live-85c9a80817ea44dab6f853aa2d9cdf86"

# Параллельные запросы к Scrapfly API
SCRAPFLY_SEMAPHORE: int = 2

# Модель для AI extraction
SCRAPFLY_EXTRACTION_MODEL: str = "LLM/GPT4o"

# Таймаут запроса
SCRAPFLY_TIMEOUT: int = 60  # секунды

# Retry политика
SCRAPFLY_RETRY_COUNT: int = 3
SCRAPFLY_RETRY_BASE_DELAY: float = 2.0  # секунды

# JS Render настройки
# Режимы: "all" (всегда), "none" (никогда), "allowlist", "blocklist"
JS_RENDER_MODE: str = "blocklist"
JS_RENDER_DOMAINS: list[str] = [
    # Домены НЕ требующие JS (статические страницы)
    "partzilla.com",
    "boats.net",
]

# ============================================================================
# Exchange API Configuration (Currency Conversion)
# ============================================================================

# Поддерживаемые валюты
SUPPORTED_CURRENCIES: set[str] = {"USD", "EUR", "GBP", "CAD", "AUD", "JPY", "RUB"}

# TTL кэша курсов (секунды)
EXCHANGE_CACHE_TTL: float = 3600.0  # 1 час

# Таймаут запроса курсов
EXCHANGE_API_TIMEOUT: int = 10  # секунды

# ============================================================================
# Price Validation Configuration (Web Search)
# ============================================================================

# Границы валидной цены (USD)
PRICE_MIN_VALID: float = 1.0
PRICE_MAX_VALID: float = 50000.0

# ============================================================================
# Weight Conversion Factors
# ============================================================================

# Конвертация в килограммы
WEIGHT_CONVERSION: dict[str, float] = {
    "kg": 1.0,
    "g": 0.001,
    "lb": 0.453592,
    "lbs": 0.453592,
    "oz": 0.0283495,
}


# OEM бренды (производители оригинальных запчастей)
# Используется для валидации и классификации
OEM_BRANDS: set[str] = {
    # Автоконцерны VAG
    'AUDI', 'VOLKSWAGEN', 'VW', 'VAG', 'SKODA', 'SEAT', 'PORSCHE', 'LAMBORGHINI',
    'BENTLEY', 'BUGATTI',
    # Mercedes/Daimler
    'MERCEDES', 'MERCEDES BENZ', 'BENZ', 'MAYBACH', 'AMG',
    # BMW Group
    'BMW', 'MINI', 'ROLLS ROYCE',
    # Toyota Group
    'TOYOTA', 'LEXUS',
    # Nissan/Renault
    'NISSAN', 'INFINITI',
    # Honda
    'HONDA', 'ACURA',
    # Японские
    'MAZDA', 'SUZUKI', 'MITSUBISHI', 'SUBARU', 'ISUZU', 'DAIHATSU',
    # Корейские
    'HYUNDAI', 'KIA', 'DAEWOO', 'SSANGYONG',
    # GM
    'CHEVROLET', 'CADILLAC', 'GMC', 'BUICK',
    # Chrysler/Stellantis
    'CHRYSLER', 'DODGE', 'JEEP', 'RAM',
    # Ford
    'FORD', 'LINCOLN',
    # Stellantis Europe
    'OPEL', 'VAUXHALL', 'PEUGEOT', 'CITROEN', 'DS', 'ALFA ROMEO', 'FIAT', 'LANCIA', 'MASERATI',
    # Renault
    'RENAULT', 'DACIA',
    # Итальянские премиум
    'FERRARI', 'ASTON MARTIN',
    # Британские
    'JAGUAR', 'LAND ROVER', 'RANGE ROVER',
    # Скандинавские
    'VOLVO', 'SAAB',
    # Китайские
    'GEELY', 'CHERY', 'HAVAL', 'GREAT WALL', 'BYD', 'MG', 'LIFAN', 'FAW', 'BAIC', 'JAC', 'ZOTYE', 'GONOW',
    # Азиатские
    'PROTON', 'PERODUA', 'TATA', 'MAHINDRA',
    # Грузовые
    'HINO', 'SCANIA', 'MAN', 'IVECO', 'DAF',
    # OEM производители запчастей — тормоза
    'BOSCH', 'BREMBO', 'FERODO', 'TEXTAR', 'JURID', 'BENDIX', 'NISSIN', 'ATE', 'TRW', 'AKEBONO', 'ADVICS',
    # OEM — подвеска/рулевое
    'ZF', 'LEMFOERDER', 'LEMFORDER', 'FEBEST', 'CTR', 'KYB', 'MONROE', 'BILSTEIN', 'KAYABA',
    # OEM — сцепление/трансмиссия
    'LUK', 'SACHS', 'AISIN', 'SCHAEFFLER',
    # OEM — электрика/зажигание
    'HELLA', 'VDO', 'DELPHI', 'DENSO', 'NGK', 'BERU', 'VALEO', 'HITACHI', 'OSRAM', 'PHILIPS',
    'PIERBURG', 'WAHLER', 'SIEMENS', 'SIMENS',
    # OEM — фильтры
    'MAHLE', 'KNECHT', 'MANN', 'HENGST', 'FILTRON', 'WIX', 'K&N',
    # OEM — охлаждение
    'NISSENS',
    # OEM — приводные ремни
    'DAYCO', 'GATES', 'CONTINENTAL', 'INA',
    # OEM — aftermarket quality
    'FEBI', 'MEYLE', 'SWAG', 'MAPCO', 'TOPRAN', 'HERTH+BUSS', 'HANS PRIES', 'VAICO',
    # OEM — турбины
    'BORGWARNER', 'GARRETT', 'HOLSET',
    # OEM — подшипники
    'NTN', 'NSK', 'SKF', 'TIMKEN',
    # OEM — выхлоп
    'BOSAL', 'WALKER',
    # OEM — уплотнения
    'NOK', 'SUMITOMO',
    # Масла и жидкости
    'MOBIL', 'CASTROL', 'SHELL', 'TOTAL', 'LIQUI MOLY', 'MOTUL', 'RAVENOL', 'PETRONAS', 'FUCHS',
    'ENEOS', 'IDEMITSU', 'ZIC',
    # Прочие OEM
    'ERSA', 'HENGSTLER',
    # Powersports / BRP
    'BRP', 'CAN AM', 'CAN-AM', 'CANAM', 'SEA DOO', 'SEA-DOO', 'SEADOO',
    'SKI DOO', 'SKI-DOO', 'SKIDOO', 'LYNX', 'OUTLANDER', 'MAVERICK', 'SPARK',
    'COMMANDER', 'DEFENDER', 'RENEGADE', 'SUMMIT', 'XPS', 'LINQ', 'G3',
    'CAN AM SPYDER', 'SPYDER', 'RYKER', 'ROTAX', 'EVINRUDE', 'SEA', 'DOO',
    # Marine / Mercury
    'MERCURY', 'MERCURY MARINE', 'QUICKSILVER', 'VESSELVIEW', 'SMARTCRAFT',
    'ACTIVE TRIM', 'DTS', 'NMEA',
}
