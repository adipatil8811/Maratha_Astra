"""Idempotent enrichment seeder for THE MARATHA CHRONICLES cinematic timeline.

Updates existing HistoricalPeriod rows into the seven documentary chapters
(preserving all IDs and slugs) and enriches TimelineEvent rows with verified
geographic coordinates, authentic project images, detailed notes, and Marathi
translations without overwriting curator-edited non-empty fields.
"""

from __future__ import annotations

from models import HistoricalLocation, HistoricalPeriod, TimelineEvent, db

CHAPTER_DEFINITIONS = [
    {
        "chapter_number": 1,
        "slug": "early-emergence-and-shahaji-era",
        "name": "Early Life and Foundations",
        "name_mr": "प्रारंभिक जीवन आणि स्वराज्याची बीजे",
        "date_range": "1630 – 1645 CE",
        "date_range_mr": "१६३० – १६४५ इ.स.",
        "start_year": 1630,
        "end_year": 1645,
        "summary": (
            "From the birth of Chhatrapati Shivaji Maharaj at Shivneri Fort (19 February 1630) "
            "and the formative mentorship of Rajmata Jijabai to the early foundations laid by "
            "Shahaji Raje Bhosale across Pune and the Sahyadri Maval."
        ),
        "summary_mr": (
            "किल्ले शिवनेरीवर छत्रपती शिवाजी महाराजांचा जन्म (१९ फेब्रुवारी १६३०), राजमाता जिजाबाईंचे संस्कार "
            "आणि शहाजी राजे भोसले यांनी पुणे व मावळ परिसरात रचलेला स्वराज्याचा पाया."
        ),
        "overview_essay": (
            "Rooted in the Deccan's turbulent Sultanate politics, the early decades shaped a new vision "
            "of self-rule (Hindavi Swarajya). Shahaji Raje Bhosale demonstrated Maratha military agency at "
            "Bhatvadi (1624), while Rajmata Jijabai nurtured young Shivaji in Pune's jagir with deep "
            "ethical purpose, administrative discipline, and intimacy with the Sahyadri terrain."
        ),
        "overview_essay_mr": (
            "दख्खनमधील सुलतानी संघर्षाच्या पार्श्वभूमीवर या दशकांनी हिंदवी स्वराज्याच्या संकल्पनेला आकार दिला. "
            "शहाजी राजे भोसले यांनी भाटवडीच्या लढाईत (१६२४) मराठ्यांचे लष्करी सामर्थ्य दाखवून दिले, तर राजमाता "
            "जिजाबाईंनी पुणे जहागिरीत बाल शिवरायांना न्याय, नीती, प्रशासन आणि सह्याद्रीच्या भूगोलाचे धडे दिले."
        ),
        "military_doctrine": "Early Mavala infantry mobilization, hill-fort reconnaissance, and terrain mastery.",
        "military_doctrine_mr": "मावळ पायदळाची उभारणी, डोंगरी किल्ल्यांची पाहणी आणि सह्याद्रीच्या भूगोलाचा कुशल वापर.",
        "background_image_path": "images/forts/torna.jpg",
        "background_caption": "Torna Fort (Prachandagad), Velhe — among the earliest strongholds secured for Swarajya (c. 1646).",
        "background_caption_mr": "किल्ले तोरणा (प्रचंडगड), वेल्हे — स्वराज्यासाठी घेतलेल्या पहिल्या किल्ल्यांपैकी एक (सु. १६४६).",
        "background_attribution": "Archival project photograph — Torna Fort (Prachandagad), Pune District, Maharashtra.",
        "background_source_url": "",
    },
    {
        "chapter_number": 2,
        "slug": "foundation-of-swarajya-shivaji-maharaj",
        "name": "Establishment of Swarajya",
        "name_mr": "स्वराज्याची स्थापना",
        "date_range": "1645 – 1674 CE",
        "date_range_mr": "१६४५ – १६७४ इ.स.",
        "start_year": 1645,
        "end_year": 1674,
        "summary": (
            "Capture of Torna Fort (c. 1646), consolidation of Sahyadri and Konkan sea forts including "
            "Vijaydurg and Sindhudurg, victories at Pratapgad (1659), Pavan Khind (1660), Sinhagad (1670), "
            "and Salher (1672), plus the Treaty of Purandar (1665) and Agra escape (1666)."
        ),
        "summary_mr": (
            "तोरणा किल्ला स्वराज्यात दाखल (सु. १६४६), विजयदुर्ग व सिंधुदुर्ग जलदुर्गांची उभारणी, प्रतापगड (१६५९), "
            "पावनखिंड (१६६०), सिंहगड (१६७०) व साल्हेर (१६७२) येथील विजय, पुरंदरचा तह (१६६५) आणि आग्र्याहून सुटका (१६६६)."
        ),
        "overview_essay": (
            "Between 1645 and 1674, Swarajya matured from a regional jagir into a formidable military state. "
            "Facing both the Adilshahi Sultanate and the Mughal Empire, Shivaji Maharaj combined asymmetric "
            "mountain warfare (ganimi kava), disciplined intelligence, coastal fortification at Vijaydurg and "
            "Sindhudurg, and astute diplomacy culminating in open-field victory at Salher (1672)."
        ),
        "overview_essay_mr": (
            "१६४५ ते १६७४ दरम्यान स्वराज्य एका प्रादेशिक जहागिरीतून भक्कम लष्करी राज्यात रूपांतरित झाले. "
            "आदिलशाही व मुघल या दोन्ही बलाढ्य सत्तांशी सामना करताना शिवाजी महाराजांनी गनिमी कावा, चोख हेरखाते, "
            "विजयदुर्ग व सिंधुदुर्ग सारखे जलदुर्ग आणि मुत्सद्दी धोरणे यांचा प्रभावी संगम साधला."
        ),
        "military_doctrine": "Ganimi kava (mobile asymmetric warfare), mountain pass ambushes, and littoral sea-fort defense.",
        "military_doctrine_mr": "गनिमी कावा, डोंगरी खिंडीतील व्यूहरचना आणि सागरी किल्ल्यांवर आधारित किनारी संरक्षण.",
        "background_image_path": "images/forts/pratapgad.jpg",
        "background_caption": "Pratapgad Fort, Satara — strategic stronghold overlooking the Jawali valley and site of the 1659 battle.",
        "background_caption_mr": "किल्ले प्रतापगड, सातारा — जावळी खोऱ्यावरील मोक्याचा किल्ला व १६५९ च्या संग्रामाचे साक्षीदार स्थान.",
        "background_attribution": "Archival project photograph — Pratapgad Fort, Satara District, Maharashtra.",
        "background_source_url": "",
    },
    {
        "chapter_number": 3,
        "slug": "sambhaji-maharaj-resistance",
        "name": "Reign of Chhatrapati Shivaji Maharaj",
        "name_mr": "छत्रपती शिवाजी महाराजांचे शासन",
        "date_range": "1674 – 1680 CE",
        "date_range_mr": "१६७४ – १६८० इ.स.",
        "start_year": 1674,
        "end_year": 1680,
        "summary": (
            "The historic Rajyabhisheka coronation at Raigad Fort (6 June 1674), Ashtapradhan Mandal "
            "governance, the Southern Digvijay expedition (1677–1678), naval fortification of Khanderi "
            "Island (1679), and enduring sovereign institutions."
        ),
        "summary_mr": (
            "रायगडावरील ऐतिहासिक राज्याभिषेक (६ जून १६७४), अष्टप्रधान राज्यव्यवस्था, दक्षिण दिग्विजय मोहीम "
            "(१६७७–१६७८), खांदेरी बेटाची आरमारी तटबंदी (१६७९) आणि सार्वभौम स्वराज्याच्या भक्कम संस्था."
        ),
        "overview_essay": (
            "Following the 1674 Rajyabhisheka at Raigad, Chhatrapati Shivaji Maharaj proclaimed a sovereign "
            "Maratha monarchy governed by the salaried eight-minister Ashtapradhan Mandal, supported by "
            "direct rayatwari revenue reforms, Marathi administrative vocabulary, southern expansion to Gingee, "
            "and fortified naval bases contesting European and Siddi supremacy along the Konkan coast."
        ),
        "overview_essay_mr": (
            "१६७४ मध्ये रायगडावर राज्याभिषेक होऊन अष्टप्रधान मंडळावर आधारित स्वतंत्र स्वराज्य, न्याय्य महसूल व्यवस्था, "
            "मराठी राज्यकारभार, जिंजीपर्यंत दक्षिण विस्तार आणि कोकण किनाऱ्यावर प्रबळ आरमार प्रस्थापित झाले."
        ),
        "military_doctrine": "Combined hill-fort stewardship, sovereign administration, southern projection, and naval defense.",
        "military_doctrine_mr": "गडकोट संरक्षण, सुसंघटित राज्यकारभार, दक्षिण दिग्विजय आणि सागरी आरमारी धोरण.",
        "background_image_path": "images/heritage/raigad_statue.jpg",
        "background_caption": "Royal throne enclosure and memorial statue at Raigad Fort — seat of the 1674 Rajyabhisheka.",
        "background_caption_mr": "किल्ले रायगड येथील राजसभा व पुतळा — १६७४ च्या ऐतिहासिक राज्याभिषेकाचे स्थान.",
        "background_attribution": "Archival project photograph — Raigad Fort royal court, Maharashtra.",
        "background_source_url": "",
    },
    {
        "chapter_number": 4,
        "slug": "war-of-27-years-rajaram-tarabai",
        "name": "Resistance and Continuation of Swarajya",
        "name_mr": "प्रतिकार आणि स्वराज्याचे सातत्य",
        "date_range": "1680 – 1707 CE",
        "date_range_mr": "१६८० – १७०७ इ.स.",
        "start_year": 1680,
        "end_year": 1707,
        "summary": (
            "Unwavering defense of Swarajya through the 27-year Deccan war under Chhatrapati Sambhaji Maharaj, "
            "Chhatrapati Rajaram Maharaj, and Maharani Tarabai—supported by Santaji Ghorpade, Dhanaji Jadhav, "
            "and Sarkhel Kanhoji Angre."
        ),
        "summary_mr": (
            "छत्रपती संभाजी महाराज, छत्रपती राजाराम महाराज आणि महाराणी ताराबाई यांच्या नेतृत्वाखाली २७ वर्षांच्या "
            "दख्खन युद्धात स्वराज्याचे अखंड रक्षण — संताजी घोरपडे, धनाजी जाधव आणि सरखेल कान्होजी आंग्रे यांच्या "
            "पराक्रमासह."
        ),
        "overview_essay": (
            "Confronted by Emperor Aurangzeb's massive imperial invasion of the Deccan, the Maratha state "
            "transformed into a decentralized, resilient war of survival. Sambhaji Maharaj resisted for nearly "
            "a decade across Ramsej, Janjira, and Konkan; after his execution in 1689, Rajaram Maharaj shifted "
            "the royal court to Gingee while mobile cavalry commanders and Maharani Tarabai exhausted imperial "
            "armies until 1707."
        ),
        "overview_essay_mr": (
            "औरंगजेबाच्या प्रचंड दख्खन मोहिमेविरुद्ध मराठ्यांनी २७ वर्षे विकेंद्रित स्वातंत्र्ययुद्ध लढवले. "
            "छत्रपती संभाजी महाराजांनी रामसेज, जंजिरा व कोकणात जवळपास दशकभर लढा दिला; १६८९ च्या बलिदानानंतर "
            "छत्रपती राजाराम महाराजांनी जिंजीस केंद्र हलवले आणि संताजी-धनाजी तसेच महाराणी ताराबाईंच्या नेतृत्वाखाली "
            "१७०७ पर्यंत स्वराज्य अबाधित ठेवले."
        ),
        "military_doctrine": "Decentralized multi-front resistance, deep cavalry disruption of supply lines, and coastal resilience.",
        "military_doctrine_mr": "विकेंद्रित बहुआयामी प्रतिकार, मुघल रसद मार्गांवर घोडदळाचे हल्ले आणि किनारी संरक्षण.",
        "background_image_path": "images/forts/panhala.jpg",
        "background_caption": "Panhala Fort, Kolhapur — major defensive anchor and later seat of Karvir during the resistance era.",
        "background_caption_mr": "किल्ले पन्हाळा, कोल्हापूर — स्वातंत्र्ययुद्धातील महत्त्वाचा दुर्ग व पुढील करवीर राजधानीचे केंद्र.",
        "background_attribution": "Archival project photograph — Panhala Fort, Kolhapur District, Maharashtra.",
        "background_source_url": "",
    },
    {
        "chapter_number": 5,
        "slug": "shahu-maharaj-and-peshwa-rise",
        "name": "Maratha Resurgence and Expansion",
        "name_mr": "मराठा पुनरुत्थान आणि विस्तार",
        "date_range": "1707 – 1740 CE",
        "date_range_mr": "१७०७ – १७४० इ.स.",
        "start_year": 1707,
        "end_year": 1740,
        "summary": (
            "Consolidation under Chhatrapati Shahu I at Satara, administrative and fiscal foundations by "
            "Peshwa Balaji Vishwanath (including the 1719 Chauth & Sardeshmukhi sanads), the Ajnapatra (1715), "
            "and Peshwa Bajirao I's undefeated lightning campaigns across Palkhed, Bhopal, and Delhi."
        ),
        "summary_mr": (
            "साताऱ्याच्या गादीवर छत्रपती शाहू महाराज, पेशवा बाळाजी विश्वनाथांचे आर्थिक व प्रशासकीय संघटन (१७१९ च्या "
            "चौथ व सरदेशमुखी सनदा), आज्ञापत्र ग्रंथ (१७१५) आणि पेशवा बाजीराव पहिल्यांच्या पालखेड, भोपाळ व दिल्ली "
            "येथील अजेय मोहिमा."
        ),
        "overview_essay": (
            "Following 1707, the Maratha polity reorganized around Satara and the Peshwa secretariat in Pune. "
            "Balaji Vishwanath codified revenue rights across the Deccan, while his son Bajirao I pioneered "
            "fast long-range cavalry operations—outmaneuvering Nizam-ul-Mulk at Palkhed (1728) and projecting "
            "Maratha influence into Malwa, Bundelkhand, Gujarat, and the gates of Delhi (1737)."
        ),
        "overview_essay_mr": (
            "१७०७ नंतर मराठा सत्ता सातारा व पुण्यातील पेशवाई सचिवालयाभोवती संघटित झाली. बाळाजी विश्वनाथांनी "
            "दख्खनमधील चौथ-सरदेशमुखी हक्क मिळवले, तर बाजीराव पहिल्यांनी वेगवान घोडदळाच्या बळावर पालखेड (१७२८) येथे "
            "निजामाचा पराभव करून माळवा, बुंदेलखंड, गुजरात आणि दिल्लीपर्यंत (१७३७) मराठा प्रभाव विस्तारला."
        ),
        "military_doctrine": "Strategic encirclement via rapid long-range cavalry maneuvers without pitched siege delays.",
        "military_doctrine_mr": "वेगवान व लांब पल्ल्याच्या घोडदळाद्वारे वेढ्याशिवाय निर्णायक व्यूहात्मक घेराबंदी.",
        "background_image_path": "images/heritage/shaniwar_wada.jpg",
        "background_caption": "Shaniwar Wada, Pune — executive citadel constructed during the rise of Peshwa Bajirao I (1732).",
        "background_caption_mr": "शनिवारवाडा, पुणे — पेशवा बाजीराव पहिल्यांच्या काळात बांधलेला कार्यकारी राजवाडा (१७३२).",
        "background_attribution": "Archival project photograph — Shaniwar Wada fortification wall, Pune, Maharashtra.",
        "background_source_url": "",
    },
    {
        "chapter_number": 6,
        "slug": "confederacy-panipat-and-resurrection",
        "name": "Era of Maratha Confederacy and Major Campaigns",
        "name_mr": "मराठा महासंघ आणि प्रमुख मोहिमा",
        "date_range": "1740 – 1761 CE",
        "date_range_mr": "१७४० – १७६१ इ.स.",
        "start_year": 1740,
        "end_year": 1761,
        "summary": (
            "Zenith of the pan-Indian Maratha confederacy—extending influence across the subcontinent "
            "to Attock—alongside the naval setback at Vijaydurg (1756) and the fateful Third Battle "
            "of Panipat on 14 January 1761."
        ),
        "summary_mr": (
            "अटकेपर्यंत पोहोचलेला अखिल भारतीय मराठा महासंघाचा विस्तार, विजयदुर्गावरील आरमारी धक्का (१७५६) "
            "आणि १४ जानेवारी १७६१ रोजीचा निर्णायक पानिपतचा तिसरा संग्राम."
        ),
        "overview_essay": (
            "Under Peshwa Balaji Bajirao (Nanasaheb), allied confederate houses—Shinde, Holkar, Bhonsale "
            "of Nagpur, and Gaekwad—projected Maratha authority across northern, eastern, and southern India. "
            "This unprecedented expansion culminated in the confrontation with Ahmad Shah Abdali at Panipat "
            "on 14 January 1761, a devastating battlefield loss whose political aftermath reshaped northern India."
        ),
        "overview_essay_mr": (
            "पेशवा बाळाजी बाजीराव (नानासाहेब) यांच्या काळात शिंदे, होळकर, नागपूरकर भोसले व गायकवाड या महासंघीय "
            "सरदारांनी उत्तर, पूर्व व दक्षिण भारतात मराठा प्रभाव प्रस्थापित केला. या विस्ताराचा कळस १४ जानेवारी १७६१ "
            "रोजी अहमदशाह अब्दालीविरुद्धच्या पानिपतच्या तिसऱ्या लढाईत झाला."
        ),
        "military_doctrine": "Pan-Indian confederate projection combining traditional cavalry with emerging European-drilled artillery.",
        "military_doctrine_mr": "पारंपरिक घोडदळ आणि आधुनिक तोफखाना यांच्या समन्वयातून अखिल भारतीय महासंघीय मोहिमा.",
        "background_image_path": "images/heritage/panipat_1761.jpg",
        "background_caption": "Historical depiction of the Third Battle of Panipat (14 January 1761) — archival painting.",
        "background_caption_mr": "पानिपतच्या तिसऱ्या लढाईचे (१४ जानेवारी १७६१) ऐतिहासिक चित्र.",
        "background_attribution": "Public-domain archival historical painting — Third Battle of Panipat (1761).",
        "background_source_url": "",
    },
    {
        "chapter_number": 7,
        "slug": "anglo-maratha-wars-and-legacy",
        "name": "Later Maratha History",
        "name_mr": "उत्तर मराठा इतिहास आणि वारसा",
        "date_range": "1761 – 1818 CE",
        "date_range_mr": "१७६१ – १८१८ इ.स.",
        "start_year": 1761,
        "end_year": 1818,
        "summary": (
            "Remarkable political and military restoration under Peshwa Madhavrao I, Mahadji Shinde, "
            "Nana Phadnavis, and Punyashlok Ahilyabai Holkar; the Treaty of Salbai (1782); and the "
            "Anglo-Maratha Wars culminating in the end of Peshwa rule in 1818."
        ),
        "summary_mr": (
            "पेशवा माधवराव पहिले, महादजी शिंदे, नाना फडणवीस आणि पुण्यश्लोक अहिल्याबाई होळकर यांच्या काळातील "
            "पुनरुत्थान, सालबाईचा तह (१७८२) आणि १८१८ मधील पेशवाईच्या अस्तापर्यंतची इंग्रज-मराठा युद्धे."
        ),
        "overview_essay": (
            "Within a decade of Panipat, Maratha authority was restored in northern India under Peshwa "
            "Madhavrao I and Mahadji Shinde, while Nana Phadnavis steadied Pune's Barbhai council. "
            "After Victory at Wadgaon (1779) and the Treaty of Salbai (1782), prolonged internal divisions "
            "and three Anglo-Maratha Wars ultimately ended Peshwa sovereignty in 1818, though Maratha "
            "administrative, architectural, and cultural traditions endured."
        ),
        "overview_essay_mr": (
            "पानिपतनंतर एका दशकातच पेशवा माधवराव पहिले व महादजी शिंदे यांनी उत्तर भारतात मराठा सत्ता पुन्हा "
            "प्रस्थापित केली, तर नाना फडणवीसांनी बारभाई कारभार सावरला. वडगावचा विजय (१७७९) व सालबाईच्या तहानंतर "
            "(१७८२) अंतर्गत मतभेद आणि तीन इंग्रज-मराठा युद्धांमुळे १८१८ मध्ये पेशवाई समाप्त झाली; मात्र मराठ्यांचा "
            "सांस्कृतिक व ऐतिहासिक वारसा कायम राहिला."
        ),
        "military_doctrine": "Modernized infantry battalions and field artillery alongside confederate diplomatic balancing.",
        "military_doctrine_mr": "आधुनिक कवायती पायदळ, तोफखाना आणि महासंघीय मुत्सद्देगिरीचा समन्वय.",
        "background_image_path": "images/forts/lohagad.jpg",
        "background_caption": "Lohagad Fort, Lonavala — western Sahyadri guardian overlooking the Bor Ghat route during the Anglo-Maratha era.",
        "background_caption_mr": "किल्ले लोहगड, लोणावळा — इंग्रज-मराठा कालखंडातील बोरघाटावर लक्ष ठेवणारा पश्चिम सह्याद्रीतील किल्ला.",
        "background_attribution": "Archival project photograph — Lohagad Fort, Pune District, Maharashtra.",
        "background_source_url": "",
    },
]

# Event enrichments keyed by year (for existing 32 canonical seed events)
EVENT_ENRICHMENTS: dict[int, dict[str, str | float]] = {
    1594: {
        "lat": 20.0258, "lng": 75.1790,
        "date_display_mr": "१५९४ (सुमारे)",
        "title_mr": "शहाजी राजे भोसले यांचा जन्म (पूर्वपीठिका)",
        "location_name_mr": "वेरूळ",
        "summary_mr": "मालोजी राजे भोसले यांच्या पोटी वेरूळ येथे शहाजी राजे यांचा जन्म; ज्यांनी पुढे दख्खनमध्ये मराठा लष्करी व राजकीय स्वायत्ततेचा पाया रचला.",
        "detailed_description": "Pre-foundation historical context: Born to Maloji Raje Bhosale at Verul (near Ellora), Shahaji Raje rose to become one of the most influential commanders and kingmakers of the Ahmadnagar and Bijapur Sultanates, directly shaping the political foundation for Swarajya.",
        "detailed_description_mr": "पूर्वपीठिका: वेरूळ येथे मालोजी राजे भोसले यांच्या घरी जन्मलेले शहाजी राजे अहमदनगर व विजापूर दरबारातील प्रभावशाली सेनानी आणि मुत्सद्दी ठरले; त्यांच्याच कार्याने पुढे स्वराज्याचा पाया घातला गेला.",
    },
    1624: {
        "lat": 19.0430, "lng": 74.8720,
        "date_display_mr": "१६२४ (सुमारे)",
        "title_mr": "भाटवडीची लढाई (पूर्वपीठिका)",
        "location_name_mr": "भाटवडी, अहमदनगर",
        "summary_mr": "मलिक अंबरच्या नेतृत्वाखालील निजामशाही सैन्यात शहाजी राजेंनी मुघल-आदिलशाही संयुक्त फौजेविरुद्ध निर्णायक शौर्य गाजवले.",
        "detailed_description": "Pre-foundation historical context: At Bhatvadi near Ahmadnagar, Shahaji Raje Bhosale distinguished himself under Malik Ambar against a combined Mughal-Adilshahi force, demonstrating early Maratha tactical mobility and guerrilla tactics.",
        "detailed_description_mr": "पूर्वपीठिका: अहमदनगरजवळील भाटवडी येथे मलिक अंबरच्या नेतृत्वाखाली शहाजी राजेंनी मुघल-आदिलशाही संयुक्त सैन्याचा पराभव करण्यात मोलाचा वाटा उचलला व मराठा गनिमी डावपेचांची चुणूक दाखवली.",
    },
    1630: {
        "lat": 19.1986, "lng": 73.8586,
        "date_display_mr": "१९ फेब्रुवारी १६३०",
        "title_mr": "छत्रपती शिवाजी महाराजांचा जन्म",
        "location_name_mr": "किल्ले शिवनेरी",
        "summary_mr": "किल्ले शिवनेरीवर राजमाता जिजाबाई व शहाजी राजे यांच्या पोटी हिंदवी स्वराज्याचे संस्थापक छत्रपती शिवाजी महाराजांचा जन्म.",
        "detailed_description": "Confirmed historical date (19 February 1630 CE / Falgun Vadya Tritiya, Saka 1551; note older historiography sometimes cited 1627). Born at Shivneri Fort near Junnar, Shivaji Maharaj was raised by Rajmata Jijabai with strong ethical grounding and devotion to Swarajya.",
        "detailed_description_mr": "प्रमाणित ऐतिहासिक तारीख: १९ फेब्रुवारी १६३० (फाल्गुन वद्य तृतीया, शके १५५१). जुन्नरजवळील शिवनेरी किल्ल्यावर जन्मलेल्या शिवाजी महाराजांवर राजमाता जिजाबाईंनी स्वराज्य, न्याय आणि शौर्याचे संस्कार केले.",
        "image_path": "images/forts/shivneri.jpg",
        "image_caption": "Shivneri Fort, Junnar — birthplace of Chhatrapati Shivaji Maharaj.",
        "image_caption_mr": "किल्ले शिवनेरी, जुन्नर — छत्रपती शिवाजी महाराजांचे जन्मस्थान.",
        "image_attribution": "Archival project photograph — Shivneri Fort, Pune District.",
    },
    1646: {
        "lat": 18.2764, "lng": 73.6214,
        "date_display_mr": "सु. १६४६",
        "title_mr": "तोरणा किल्ला (प्रचंडगड) स्वराज्यात दाखल",
        "location_name_mr": "तोरणा किल्ला",
        "summary_mr": "तारुण्याच्या उंबरठ्यावर शिवाजी महाराजांनी मावळ सहकाऱ्यांसह तोरणा किल्ला जिंकून स्वराज्याची पहिली भक्कम पायरी रोवली.",
        "detailed_description": "Approximate year (c. 1646 CE): Securing Torna (renamed Prachandagad) marked the transition from jagir administration to active fort-based sovereignty in the Sahyadri hills.",
        "detailed_description_mr": "अंदाजे वर्ष (सु. १६४६): तोरणा किल्ला (प्रचंडगड) ताब्यात घेतल्याने पुणे जहागिरीतून प्रत्यक्ष किल्ल्यांवर आधारित स्वतंत्र स्वराज्याची मुहूर्तमेढ रोवली गेली.",
        "image_path": "images/forts/torna.jpg",
        "image_caption": "Torna Fort (Prachandagad), Pune District.",
        "image_caption_mr": "किल्ले तोरणा (प्रचंडगड), पुणे जिल्हा.",
        "image_attribution": "Archival project photograph — Torna Fort.",
    },
    1653: {
        "lat": 16.5608, "lng": 73.3333,
        "date_display_mr": "१६५३",
        "title_mr": "विजयदुर्ग किल्ल्याची तटबंदी",
        "location_name_mr": "विजयदुर्ग",
        "summary_mr": "कोकण किनाऱ्यावरील विजयदुर्ग (घेरिया) किल्ल्याचा विस्तार व बळकटीकरण करून मराठा सागरी सुरक्षेचा पाया भक्कम केला.",
        "image_path": "images/forts/vijaydurg.jpg",
        "image_caption": "Vijaydurg Sea Fort — key stronghold of the Maratha Armada.",
        "image_caption_mr": "किल्ले विजयदुर्ग — मराठा आरमाराचा अभेद्य जलदुर्ग.",
        "image_attribution": "Archival project photograph — Vijaydurg Fort, Sindhudurg District.",
    },
    1657: {
        "lat": 18.2816, "lng": 73.9739,
        "date_display_mr": "१४ मे १६५७",
        "title_mr": "छत्रपती संभाजी महाराजांचा जन्म",
        "location_name_mr": "पुरंदर किल्ला",
        "summary_mr": "किल्ले पुरंदरवर छत्रपती संभाजी महाराजांचा जन्म; जे पुढे साहित्यिक, बहुभाषिक आणि अजिंक्य योद्धे छत्रपती ठरले.",
        "image_path": "images/forts/purandar.jpg",
        "image_caption": "Purandar Fort, Saswad — birthplace of Chhatrapati Sambhaji Maharaj.",
        "image_caption_mr": "किल्ले पुरंदर, सासवड — छत्रपती संभाजी महाराजांचे जन्मस्थान.",
        "image_attribution": "Archival project photograph — Purandar Fort, Pune District.",
    },
    1659: {
        "lat": 17.9372, "lng": 73.5806,
        "date_display_mr": "१० नोव्हेंबर १६५९",
        "title_mr": "प्रतापगडाची लढाई",
        "location_name_mr": "प्रतापगड किल्ला",
        "summary_mr": "प्रतापगडाच्या पायथ्याशी आदिलशाही सरदार अफझलखानाचा वध आणि जावळीच्या खोऱ्यात मराठा सैन्याचा निर्णायक विजय.",
        "image_path": "images/forts/pratapgad.jpg",
        "image_caption": "Pratapgad Fort, overlooking the Jawali valley.",
        "image_caption_mr": "किल्ले प्रतापगड, जावळी खोऱ्यावरील मोक्याचा दुर्ग.",
        "image_attribution": "Archival project photograph — Pratapgad Fort, Satara District.",
    },
    1660: {
        "lat": 16.8685, "lng": 73.8414,
        "date_display_mr": "१३ जुलै १६६०",
        "title_mr": "पावनखिंड संग्राम",
        "location_name_mr": "पावनखिंड",
        "summary_mr": "बाजीप्रभू देशपांडे व बांदल सेनेने घोडखिंडीत अतुलनीय बलिदान देत छत्रपती शिवाजी महाराजांना विशाळगडापर्यंत सुखरूप पोहोचवले.",
        "image_path": "images/forts/panhala.jpg",
        "image_caption": "Panhala Fort — starting point of the dramatic monsoon breakout to Vishalgad.",
        "image_caption_mr": "किल्ले पन्हाळा — विशाळगडाकडे केलेल्या ऐतिहासिक कूचाचा प्रारंभबिंदू.",
        "image_attribution": "Archival project photograph — Panhala Fort, Kolhapur District.",
    },
    1661: {
        "lat": 18.7710, "lng": 73.3290,
        "date_display_mr": "२ फेब्रुवारी १६६१",
        "title_mr": "उंबरखिंडची लढाई",
        "location_name_mr": "उंबरखिंड",
        "summary_mr": "दाट जंगलातील खिंडीत मुघल सरदार कारतलबखानाच्या मोठ्या फौजेवर मराठ्यांनी अचूक वेढा घालून पूर्ण शरणागती पत्करायला लावली.",
    },
    1664: {
        "lat": 16.0419, "lng": 73.4589,
        "date_display_mr": "२५ नोव्हेंबर १६६४",
        "title_mr": "सिंधुदुर्ग जलदुर्गाची पायाभरणी",
        "location_name_mr": "मालवण किनारा",
        "summary_mr": "मालवणजवळील कुरटे बेटावर सागरी सार्वभौमत्वाचे प्रतीक म्हणून सिंधुदुर्ग जलदुर्गाचे ऐतिहासिक बांधकाम सुरू.",
        "image_path": "images/forts/sindhudurg.jpg",
        "image_caption": "Sindhudurg Sea Fort, Malvan — engineered on Kurte Island to guard Konkan waters.",
        "image_caption_mr": "किल्ले सिंधुदुर्ग, मालवण — कोकण किनाऱ्याच्या रक्षणासाठी कुरटे बेटावर उभारलेला जलदुर्ग.",
        "image_attribution": "Archival project photograph — Sindhudurg Fort.",
    },
    1665: {
        "lat": 18.2816, "lng": 73.9739,
        "date_display_mr": "११ जून १६६५",
        "title_mr": "पुरंदरचा तह",
        "location_name_mr": "पुरंदर किल्ला",
        "summary_mr": "मुरारबाजी देशपांडे यांच्या पराक्रमानंतर मिर्झा राजा जयसिंह आणि शिवाजी महाराज यांच्यात २३ किल्ले सुपूर्द करण्याचा मुत्सद्दी तह.",
        "image_path": "images/forts/purandar.jpg",
        "image_caption": "Purandar Fort — site of Murarbaji Deshpande's defense and the 1665 treaty.",
        "image_caption_mr": "किल्ले पुरंदर — मुरारबाजी देशपांडे यांचा पराक्रम आणि १६६५ च्या तहाचे स्थान.",
        "image_attribution": "Archival project photograph — Purandar Fort.",
    },
    1666: {
        "lat": 18.2467, "lng": 73.6822,
        "date_display_mr": "१६६६",
        "title_mr": "आग्रा भेट आणि सुटका",
        "location_name_mr": "आग्रा / राजगड",
        "summary_mr": "आग्र्यातील मुघल नजरकैदेतून चातुर्याने सुटका करून छत्रपती शिवाजी महाराज राजगडावर सुखरूप परतले.",
        "image_path": "images/forts/rajgad.jpg",
        "image_caption": "Rajgad Fort — first capital of Swarajya where Shivaji Maharaj returned in 1666.",
        "image_caption_mr": "किल्ले राजगड — स्वराज्याची पहिली राजधानी.",
        "image_attribution": "Archival project photograph — Rajgad Fort.",
    },
    1670: {
        "lat": 18.3663, "lng": 73.7559,
        "date_display_mr": "४ फेब्रुवारी १६७०",
        "title_mr": "सिंहगड (कोंढाणा) पुनर्विजय",
        "location_name_mr": "सिंहगड किल्ला",
        "summary_mr": "सुभेदार तानाजी मालुसरे आणि मावळ्यांनी अद्वितीय शौर्य व बलिदानातून कोंढाणा किल्ला पुन्हा स्वराज्यात आणला.",
        "image_path": "images/forts/sinhagad.jpg",
        "image_caption": "Sinhagad (Kondhana) Fort, Pune District.",
        "image_caption_mr": "किल्ले सिंहगड (कोंढाणा), पुणे जिल्हा.",
        "image_attribution": "Archival project photograph — Sinhagad Fort.",
    },
    1672: {
        "lat": 20.7250, "lng": 73.9436,
        "date_display_mr": "फेब्रुवारी १६७२",
        "title_mr": "साल्हेरची लढाई",
        "location_name_mr": "साल्हेर, बागलाण",
        "summary_mr": "बागलाणच्या मैदानात मुघलांच्या मोठ्या सैन्याचा खुल्या लढाईत निर्णायक पराभव करत मराठा सामर्थ्याचा नवा अध्याय सुरू.",
    },
    1674: {
        "lat": 18.2347, "lng": 73.4464,
        "date_display_mr": "६ जून १६७४",
        "title_mr": "रायगडावर राज्याभिषेक सोहळा",
        "location_name_mr": "किल्ले रायगड",
        "summary_mr": "किल्ले रायगडावर वैदिक विधींनी छत्रपती शिवाजी महाराजांचा ऐतिहासिक राज्याभिषेक आणि अष्टप्रधान मंडळाची अधिकृत घोषणा.",
        "image_path": "images/heritage/raigad_statue.jpg",
        "image_caption": "Raigad Fort royal court enclosure where the Rajyabhisheka took place on 6 June 1674.",
        "image_caption_mr": "६ जून १६७४ रोजी झालेल्या राज्याभिषेकाचे स्थान — किल्ले रायगड राजसभा.",
        "image_attribution": "Archival project photograph — Raigad Fort.",
    },
    1677: {
        "lat": 12.2533, "lng": 79.3992,
        "date_display_mr": "१६७७–१६७८",
        "title_mr": "दक्षिण दिग्विजय मोहीम",
        "location_name_mr": "जिंजी व कर्नाटक",
        "summary_mr": "दक्षिण भारतात जिंजी, वेल्लोर आणि कर्नाटकात स्वराज्याचा विस्तार करून सामरिक संरक्षण अधिक मजबूत केले.",
        "image_path": "images/forts/gingee.jpg",
        "image_caption": "Gingee Fort (Senji), Tamil Nadu — vital southern citadel secured during 1677–1678.",
        "image_caption_mr": "जिंजी किल्ला, तामिळनाडू — १६७७–१६७८ च्या दक्षिण मोहिमेत स्वराज्यात घेतलेला अभेद्य दुर्ग.",
        "image_attribution": "Archival project photograph — Gingee Fort.",
    },
    1679: {
        "lat": 18.6347, "lng": 72.8664,
        "date_display_mr": "१६७९",
        "title_mr": "खांदेरी बेटाची तटबंदी",
        "location_name_mr": "खांदेरी बेट",
        "summary_mr": "मायनाक भंडारी व दौलतखान यांच्या नेतृत्वात ब्रिटिश व सिद्दी आरमाराचा विरोध मोडून खांदेरी बेटावर सागरी किल्ला उभारला.",
        "image_path": "images/heritage/maratha_navy_grab.jpg",
        "image_caption": "Historical depiction of Maratha naval vessels (Gurab & Galbat).",
        "image_caption_mr": "मराठा आरमारी नौकांचे (गुराब व गलबत) ऐतिहासिक चित्र.",
        "image_attribution": "Archival maritime illustration — Maratha Armada.",
    },
    1680: {
        "lat": 18.2347, "lng": 73.4464,
        "date_display_mr": "३ एप्रिल १६८०",
        "title_mr": "छत्रपती शिवाजी महाराजांचे महानिर्वाण",
        "location_name_mr": "किल्ले रायगड",
        "summary_mr": "किल्ले रायगडावर युगप्रवर्तक छत्रपती शिवाजी महाराजांचे निधन; त्यांनी उभारलेले स्वराज्य पुढे पिढ्यान्पिढ्या प्रेरणादायी ठरले.",
        "image_path": "images/forts/raigad.jpg",
        "image_caption": "Raigad Fort — capital of Hindavi Swarajya and final resting place of Chhatrapati Shivaji Maharaj.",
        "image_caption_mr": "किल्ले रायगड — स्वराज्याची राजधानी आणि छत्रपती शिवाजी महाराजांचे समाधीस्थान.",
        "image_attribution": "Archival project photograph — Raigad Fort.",
    },
    1682: {
        "lat": 20.0885, "lng": 73.7689,
        "date_display_mr": "१६८२–१६८८",
        "title_mr": "रामसेजचा सहा वर्षांचा लढा व गोवा मोहीम",
        "location_name_mr": "रामसेज / कोकण",
        "summary_mr": "छत्रपती संभाजी महाराजांच्या काळात नाशिकजवळील रामसेज किल्ल्याने सहा वर्षे मुघल वेढा थोपवून धरला.",
    },
    1687: {
        "lat": 17.9537, "lng": 73.8902,
        "date_display_mr": "१६८७",
        "title_mr": "वाईची लढाई",
        "location_name_mr": "वाई, सातारा",
        "summary_mr": "वाईच्या लढाईत मराठा सेनेने मुघलांचा पराभव केला; मात्र सरनौबत हंबीरराव मोहिते यांना वीरगती प्राप्त झाली.",
    },
    1689: {
        "lat": 12.2533, "lng": 79.3992,
        "date_display_mr": "११ मार्च १६८९",
        "title_mr": "संभाजी महाराजांचे बलिदान व जिंजीस स्थलांतर",
        "location_name_mr": "तुळापूर / रायगड / जिंजी",
        "summary_mr": "छत्रपती संभाजी महाराजांच्या बलिदानानंतर स्वराज्याचा लढा अखंड ठेवण्यासाठी छत्रपती राजाराम महाराजांनी जिंजीस केंद्र हलवले.",
        "image_path": "images/forts/gingee.jpg",
        "image_caption": "Gingee Fort, Tamil Nadu — eastern anchor of Maratha resistance after 1689.",
        "image_caption_mr": "जिंजी किल्ला, तामिळनाडू — १६८९ नंतरच्या स्वातंत्र्ययुद्धाचे दक्षिणेकडील केंद्र.",
        "image_attribution": "Archival project photograph — Gingee Fort.",
    },
    1695: {
        "lat": 16.5608, "lng": 73.3333,
        "date_display_mr": "१६९५–१६९८",
        "title_mr": "संताजी-धनाजींचे गनिमी विजय व कान्होजी आंग्रेंची सरखेल नेमणूक",
        "location_name_mr": "कर्नाटक व कोकण किनारा",
        "summary_mr": "संताजी घोरपडे व धनाजी जाधव यांनी मुघल फौजांना दख्खनभर जेरीस आणले, तर कान्होजी आंग्रे यांची सरखेल म्हणून नियुक्ती झाली.",
        "image_path": "images/forts/suvarnadurg.jpg",
        "image_caption": "Suvarnadurg Sea Fort — key coastal bastion of the Angre naval lineage.",
        "image_caption_mr": "किल्ले सुवर्णदुर्ग — आंग्रे आरमारी परंपरेचे प्रमुख सागरी केंद्र.",
        "image_attribution": "Archival project photograph — Suvarnadurg Fort.",
    },
    1700: {
        "lat": 17.6744, "lng": 73.9989,
        "date_display_mr": "१७००–१७०७",
        "title_mr": "महाराणी ताराबाईंचा राज्यकारभार",
        "location_name_mr": "सातारा / पन्हाळा / माळवा",
        "summary_mr": "राजाराम महाराजांच्या निधनानंतर महाराणी ताराबाईंनी सात वर्षे समर्थ नेतृत्व करत मुघलांचा प्रतिकार उत्तरेपर्यंत नेला.",
        "image_path": "images/forts/ajinkyatara.jpg",
        "image_caption": "Ajinkyatara Fort, Satara — pivotal citadel during the War of 27 Years.",
        "image_caption_mr": "किल्ले अजिंक्यतारा, सातारा — २७ वर्षांच्या स्वातंत्र्ययुद्धातील महत्त्वाचा दुर्ग.",
        "image_attribution": "Archival project photograph — Ajinkyatara Fort.",
    },
    1708: {
        "lat": 17.6744, "lng": 73.9989,
        "date_display_mr": "१२ जानेवारी १७०८",
        "title_mr": "साताऱ्यात छत्रपती शाहू महाराजांचा राज्याभिषेक",
        "location_name_mr": "सातारा",
        "summary_mr": "मुघल कैदेतून सुटका झाल्यानंतर सातारा गादीवर छत्रपती शाहू महाराज विराजमान झाले व नव्या राजकीय पर्वास सुरुवात झाली.",
        "image_path": "images/forts/ajinkyatara.jpg",
        "image_caption": "Ajinkyatara overlooking Satara — seat of Chhatrapati Shahu I.",
        "image_caption_mr": "साताऱ्यावरील अजिंक्यतारा किल्ला — छत्रपती शाहू महाराजांच्या गादीचे केंद्र.",
        "image_attribution": "Archival project photograph — Ajinkyatara Fort.",
    },
    1719: {
        "lat": 16.7050, "lng": 74.2433,
        "date_display_mr": "१७१५ / १७१९",
        "title_mr": "आज्ञापत्र ग्रंथ व १७१९ च्या चौथ सनदा",
        "location_name_mr": "कोल्हापूर / दिल्ली",
        "summary_mr": "रामचंद्रपंत अमात्य यांचा 'आज्ञापत्र' ग्रंथ (१७१५) आणि पेशवा बाळाजी विश्वनाथांनी दिल्लीहून मिळवलेल्या १७१९ च्या चौथ-सरदेशमुखी सनदा.",
    },
    1728: {
        "lat": 19.9975, "lng": 74.7450,
        "date_display_mr": "२८ फेब्रुवारी १७२८",
        "title_mr": "पालखेडची लढाई",
        "location_name_mr": "पालखेड, महाराष्ट्र",
        "summary_mr": "पेशवा बाजीराव पहिल्यांनी केवळ वेगवान घोडदळाच्या डावपेचांनी निजामाची कोंडी करून निर्णायक विजय मिळवला.",
    },
    1738: {
        "lat": 18.5196, "lng": 73.8554,
        "date_display_mr": "१७३७–१७३८",
        "title_mr": "दिल्ली मोहीम आणि भोपाळचा विजय",
        "location_name_mr": "दिल्ली व भोपाळ",
        "summary_mr": "पेशवा बाजीराव पहिल्यांनी दिल्लीच्या दारापर्यंत धडक मारून १७३८ मध्ये भोपाळ येथे निजामाविरुद्ध मोठा विजय मिळवला.",
        "image_path": "images/heritage/shaniwar_wada.jpg",
        "image_caption": "Shaniwar Wada, Pune — strategic headquarters of the expanding Maratha polity.",
        "image_caption_mr": "शनिवारवाडा, पुणे — विस्तारणाऱ्या मराठा सत्तेचे प्रमुख केंद्र.",
        "image_attribution": "Archival project photograph — Shaniwar Wada.",
    },
    1758: {
        "lat": 16.5608, "lng": 73.3333,
        "date_display_mr": "१७५६–१७५८",
        "title_mr": "विजयदुर्ग पतन आणि अटकेपर्यंत विस्तार",
        "location_name_mr": "विजयदुर्ग / अटक",
        "summary_mr": "१७५६ मध्ये विजयदुर्गावर आरमारी धक्का बसला, तरीही १७५८ पर्यंत उत्तर भारतात अटकेपर्यंत मराठ्यांचे भगवे निशाण फडकले.",
        "image_path": "images/heritage/maratha_map_1759.jpg",
        "image_caption": "Historical map illustrating the expanse of Maratha influence in c. 1759 (illustrative archival chart).",
        "image_caption_mr": "सु. १७५९ मधील मराठा प्रभावाचा विस्तार दर्शवणारा ऐतिहासिक नकाशा (प्रातिनिधिक अभिलेख चित्र).",
        "image_attribution": "Archival historical map — Maratha Confederacy c. 1759.",
    },
    1761: {
        "lat": 29.3909, "lng": 76.9635,
        "date_display_mr": "१४ जानेवारी १७६१",
        "title_mr": "पानिपतची तिसरी लढाई",
        "location_name_mr": "पानिपत, हरियाणा",
        "summary_mr": "अहमदशाह अब्दालीच्या फौजेशी पानिपतच्या मैदानात झालेला भीषण संग्राम — भारतीय इतिहासातील अत्यंत निर्णायक व त्यागपूर्ण लढाई.",
        "image_path": "images/heritage/panipat_1761.jpg",
        "image_caption": "Historical painting depicting the Third Battle of Panipat (14 January 1761).",
        "image_caption_mr": "पानिपतच्या तिसऱ्या लढाईचे (१४ जानेवारी १७६१) ऐतिहासिक चित्र.",
        "image_attribution": "Public-domain archival painting — Third Battle of Panipat.",
    },
    1771: {
        "lat": 18.5195, "lng": 73.8553,
        "date_display_mr": "१७६३–१७७१",
        "title_mr": "माधवराव पहिले व महादजी शिंदे यांच्या नेतृत्वात पुनरुत्थान",
        "location_name_mr": "पुणे / महेश्वर / दिल्ली",
        "summary_mr": "पानिपतनंतर एका दशकातच पेशवा माधवराव पहिले, महादजी शिंदे आणि अहिल्याबाई होळकर यांच्या कर्तृत्वाने मराठा सत्तेचे पुनरुत्थान.",
        "image_path": "images/heritage/mahadji_letter.jpg",
        "image_caption": "Authentic Modi-script archival dispatch of Mahadji Shinde.",
        "image_caption_mr": "महादजी शिंदे यांचे अस्सल मोडी लिपीतील हस्तलिखित पत्र.",
        "image_attribution": "Archival manuscript facsimile — Modi-script correspondence.",
    },
    1782: {
        "lat": 18.7380, "lng": 73.6350,
        "date_display_mr": "१७७९ / १७८२",
        "title_mr": "वडगावचा विजय आणि सालबाईचा तह",
        "location_name_mr": "वडगाव / सालबाई",
        "summary_mr": "पहिल्या इंग्रज-मराठा युद्धात वडगाव येथे मराठ्यांचा विजय व १७८२ मधील सालबाईच्या तहाने २० वर्षांची राजकीय स्थिरता.",
        "image_path": "images/forts/lohagad.jpg",
        "image_caption": "Lohagad Fort — guarding the western trade corridor near Wadgaon.",
        "image_caption_mr": "किल्ले लोहगड — वडगाव परिसरातील पश्चिम घाटमार्गाचा रक्षक दुर्ग.",
        "image_attribution": "Archival project photograph — Lohagad Fort.",
    },
    1818: {
        "lat": 18.6458, "lng": 74.0601,
        "date_display_mr": "१८०३–१८१८",
        "title_mr": "दुसरे व तिसरे इंग्रज-मराठा युद्ध",
        "location_name_mr": "पुणे / आष्टी / कोरेगाव",
        "summary_mr": "दीर्घकालीन इंग्रज-मराठा संघर्षाअंती १८१८ मध्ये पेशवाईचा अस्त झाला; तथापि मराठी संस्कृती, अभिलेख आणि शौर्याचा वारसा चिरंतन राहिला.",
        "image_path": "images/forts/visapur.jpg",
        "image_caption": "Visapur Fort — among the hill citadels contested during the 1818 Anglo-Maratha campaign.",
        "image_caption_mr": "किल्ले विसापूर — १८१८ च्या इंग्रज-मराठा मोहिमेतील डोंगरी किल्ल्यांपैकी एक.",
        "image_attribution": "Archival project photograph — Visapur Fort, Pune District.",
    },
}


def seed_chronicles_data(force_chapters: bool = False) -> None:
    """Enrich existing HistoricalPeriod and TimelineEvent rows idempotently."""
    periods_by_num: dict[int, HistoricalPeriod] = {}
    for cdef in CHAPTER_DEFINITIONS:
        p = HistoricalPeriod.query.filter_by(slug=cdef["slug"]).first()
        created = False
        if p is None:
            p = HistoricalPeriod(slug=cdef["slug"])
            db.session.add(p)
            created = True

        should_update_copy = force_chapters or created or not p.background_image_path
        if should_update_copy:
            p.chapter_number = cdef["chapter_number"]
            p.name = cdef["name"]
            p.name_mr = cdef["name_mr"]
            p.date_range = cdef["date_range"]
            p.date_range_mr = cdef["date_range_mr"]
            p.start_year = cdef["start_year"]
            p.end_year = cdef["end_year"]
            p.summary = cdef["summary"]
            p.summary_mr = cdef["summary_mr"]
            p.overview_essay = cdef["overview_essay"]
            p.overview_essay_mr = cdef["overview_essay_mr"]
            p.military_doctrine = cdef["military_doctrine"]
            p.military_doctrine_mr = cdef["military_doctrine_mr"]
            p.is_published = True
            p.display_order = cdef["chapter_number"] * 10
        if not p.background_image_path:
            p.background_image_path = cdef["background_image_path"]
        if not p.background_caption:
            p.background_caption = cdef["background_caption"]
        if not p.background_caption_mr:
            p.background_caption_mr = cdef["background_caption_mr"]
        if not p.background_attribution:
            p.background_attribution = cdef["background_attribution"]
        db.session.flush()
        periods_by_num[cdef["chapter_number"]] = p

    # Lookup fallback coordinates from HistoricalLocation
    locs = HistoricalLocation.query.all()
    by_fort = {l.fort_id: (l.latitude, l.longitude) for l in locs if l.fort_id}
    by_battle = {l.battle_id: (l.latitude, l.longitude) for l in locs if l.battle_id}

    for ev in TimelineEvent.query.order_by(TimelineEvent.year.asc(), TimelineEvent.id.asc()).all():
        # Assign exact chapter number matching the chronological narrative
        yr = ev.year
        if yr <= 1645:
            ch_num = 1
        elif yr <= 1673:
            ch_num = 2
        elif yr <= 1680:
            ch_num = 3
        elif yr <= 1707:
            ch_num = 4
        elif yr <= 1740:
            ch_num = 5
        elif yr <= 1761:
            ch_num = 6
        else:
            ch_num = 7
        if ch_num in periods_by_num:
            ev.period_id = periods_by_num[ch_num].id

        enr = EVENT_ENRICHMENTS.get(yr, {})
        if ev.latitude is None or ev.longitude is None:
            coords = by_fort.get(ev.fort_id) or by_battle.get(ev.battle_id)
            if coords:
                ev.latitude, ev.longitude = coords
            elif "lat" in enr and "lng" in enr:
                ev.latitude = float(enr["lat"])
                ev.longitude = float(enr["lng"])

        for field in (
            "date_display_mr",
            "title_mr",
            "location_name_mr",
            "summary_mr",
            "detailed_description",
            "detailed_description_mr",
            "image_path",
            "image_caption",
            "image_caption_mr",
            "image_attribution",
        ):
            val = enr.get(field)
            if val and not getattr(ev, field, ""):
                setattr(ev, field, str(val))

    db.session.commit()
