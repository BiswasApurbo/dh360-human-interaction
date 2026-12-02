"""Authoritative institution profiles, researched knowledge items, and mode configurations.

Contains verified, source-backed facts for the 6 foundational institutions:
1. East West University (EWU)
2. Bangladesh University of Professionals (BUP)
3. Bangladesh University of Health Sciences (BUHS)
4. Square Hospitals
5. Green Life Hospital
6. East West Medical College Hospital (EWMCH)

All research verified as of 2026-11-30 from official primary websites and regulatory records.
"""

from __future__ import annotations

from dh360_hi.backend.models import KnowledgeItemRecord, KnowledgeModeRecord

RESEARCH_DATE = "2026-11-30"

# ---------------------------------------------------------------------------
# 1. East West University (EWU)
# ---------------------------------------------------------------------------
EWU_MODE = KnowledgeModeRecord(
    mode_id="univ-ewu",
    name="East West University",
    short_name="EWU",
    category="university",
    description="A leading private university in Bangladesh established in 1996 under the Private University Act 1992.",
    location="Plot A/2, Jahurul Islam Avenue, Jahurul Islam City, Aftabnagar, Dhaka-1212, Bangladesh",
    status="active",
    is_builtin=True,
    logo_url="/institutions/ewu.png",
    created_at="2026-11-30T00:00:00Z",
    updated_at="2026-11-30T00:00:00Z",
)

EWU_ITEMS: list[dict[str, str]] = [
    {
        "id": "ewu-01",
        "q_en": "What is the official full name and establishment history of East West University?",
        "a_en": "The official full name is East West University (EWU). It was established in 1996 under the Private University Act 1992 by the Progoti Foundation for Education and Development (PFED) led by Dr. Mohammed Farashuddin, with academic classes officially commencing in September 1996.",
        "q_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ের প্রাতিষ্ঠানিক পূর্ণ নাম ও প্রতিষ্ঠার ইতিহাস কি?",
        "a_bn": "বিশ্ববিদ্যালয়টির প্রাতিষ্ঠানিক পূর্ণ নাম ইস্ট ওয়েস্ট ইউনিভার্সিটি (East West University - EWU)। এটি প্রগতি ফাউন্ডেশন ফর এডুকেশন অ্যান্ড ডেভেলপমেন্ট (PFED)-এর উদ্যোগে ১৯৯২ সালের বেসরকারি বিশ্ববিদ্যালয় আইনের অধীনে ড. মোহাম্মদ ফরাসউদ্দিনের নেতৃত্বে ১৯৯৬ সালে প্রতিষ্ঠিত হয় এবং ১৯৯৬ সালের সেপ্টেম্বরে শিক্ষা কার্যক্রম শুরু করে।",
        "category": "about",
    },
    {
        "id": "ewu-02",
        "q_en": "Where is East West University located and what are its campus facilities?",
        "a_en": "East West University is located at Plot A/2, Jahurul Islam Avenue, Jahurul Islam City, Aftabnagar, Dhaka-1212, Bangladesh. Its permanent campus features Farashuddin Bhaban, modern lecture halls, advanced computer and engineering labs, an automated central library, medical center, cafeteria, and student recreation areas.",
        "q_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয় কোথায় অবস্থিত এবং এর ক্যাম্পাস সুবিধা কি কি?",
        "a_bn": "ইস্ট ওয়েস্ট ইউনিভার্সিটি প্লট এ/২, জহুরুল ইসলাম এভিনিউ, জহুরুল ইসলাম সিটি, আফতাবনগর, ঢাকা-১২১২-তে অবস্থিত। বিশ্ববিদ্যালয়ের স্থায়ী ক্যাম্পাসে রয়েছে ফরাসউদ্দিন ভবন, আধুনিক মাল্টিমিডিয়া ক্লাসরুম, অত্যাধুনিক ইঞ্জিনিয়ারিং ও কম্পিউটার ল্যাব, স্বয়ংক্রিয় সেন্ট্রাল লাইব্রেরি, মেডিকেল সেন্টার ও ক্যাফেটেরিয়া।",
        "category": "campus",
    },
    {
        "id": "ewu-03",
        "q_en": "Who is the current Vice-Chancellor and leadership of East West University?",
        "a_en": "The current Vice-Chancellor of East West University is Professor Dr. Md. Shams-Ur Rahman (Professor Shams Rahman). The Pro-Vice Chancellor is Professor Dr. Mohammad Ashik Mosaddik. The Board of Trustees is chaired by founder Dr. Mohammed Farashuddin, former Governor of Bangladesh Bank.",
        "q_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ের বর্তমান উপাচার্য এবং নেতৃত্ব কারা?",
        "a_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ের বর্তমান উপাচার্য হলেন আন্তর্জাতিক খ্যাতিসম্পন্ন শিক্ষাবিদ অধ্যাপক ড. মো. শামস-উর রহমান (অধ্যাপক শামস রহমান)। উপ-উপাচার্য হলেন অধ্যাপক ড. মোহাম্মদ আশিক মোসাদ্দিক। বিশ্ববিদ্যালয়ের ট্রাস্টি বোর্ডের চেয়ারম্যান হলেন প্রতিষ্ঠাতা ড. মোহাম্মদ ফরাসউদ্দিন (বাংলাদেশ ব্যাংকের সাবেক গভর্নর)।",
        "category": "leadership",
    },
    {
        "id": "ewu-04",
        "q_en": "What faculties and academic departments exist at East West University?",
        "a_en": "East West University operates through three academic faculties: Faculty of Sciences and Engineering (departments of CSE, EEE, Civil Engineering, Pharmacy, Genetic Engineering & Biotechnology, and Mathematical & Physical Sciences), Faculty of Business and Economics (Business Administration, Economics), and Faculty of Liberal Arts and Social Sciences (English, Law, Sociology, Social Relations, Information Studies).",
        "q_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ে কি কি অনুষদ ও একাডেমিক বিভাগ রয়েছে?",
        "a_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ে তিনটি অনুষদ রয়েছে: বিজ্ঞান ও প্রকৌশল অনুষদ (সিএসই, ট্রিপল-ই, সিভিল ইঞ্জিনিয়ারিং, ফার্মেসি, জেনেটিক ইঞ্জিনিয়ারিং ও গণিত-পদার্থবিজ্ঞান), ব্যবসায় ও অর্থনীতি অনুষদ (ব্যবসায় প্রশাসন ও অর্থনীতি), এবং মানবিক ও সমাজবিজ্ঞান অনুষদ (ইংরেজি, আইন, সমাজবিজ্ঞান, সামাজিক সম্পর্ক ও ইনফরমেশন স্টাডিজ)।",
        "category": "academics",
    },
    {
        "id": "ewu-05",
        "q_en": "How many students and faculty members are at East West University?",
        "a_en": "East West University enrolls approximately 10,000 to 12,000 students across undergraduate and postgraduate programs. It has over 300 to 400 full-time faculty members. Exact total employee count is not publicly disclosed in the verified sources.",
        "q_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ে শিক্ষার্থীর সংখ্যা ও শিক্ষক সংখ্যা কত?",
        "a_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ে স্নাতক ও স্নাতকোত্তর প্রোগ্রামে প্রায় ১০,০০০ থেকে ১২,০০০ শিক্ষার্থী অধ্যয়নরত রয়েছে। বিশ্ববিদ্যালয়ে ৩০০ থেকে ৪০০-এর অধিক পূর্ণকালীন শিক্ষক কর্মরত রয়েছেন। প্রতিষ্ঠানটির সর্বমোট কর্মীর সংখ্যা যাচাইকৃত প্রাতিষ্ঠানিক সূত্রে উন্মুক্তভাবে প্রকাশিত নয়।",
        "category": "statistics",
    },
    {
        "id": "ewu-06",
        "q_en": "What is the admission procedure at East West University?",
        "a_en": "Admissions are held in three semesters: Spring, Summer, and Fall. Candidates apply online via admission.ewubd.edu and must take a written admission test covering English and mathematics. Engineering and Pharmacy candidates require higher secondary science background.",
        "q_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ে ভর্তি প্রক্রিয়া কি?",
        "a_bn": "ইস্ট ওয়েস্ট ইউনিভার্সিটিতে বছরে তিনটি সেমিস্টারে (স্প্রিং, সামার ও ফল) শিক্ষার্থী ভর্তি করা হয়। ভর্তিচ্ছুদের admission.ewubd.edu ওয়েবসাইটের মাধ্যমে অনলাইনে আবেদন করে ইংরেজি ও গণিতের ওপর লিখিত ভর্তি পরীক্ষায় অংশগ্রহণ করতে হয়।",
        "category": "admissions",
    },
    {
        "id": "ewu-07",
        "q_en": "Which university would you recommend for higher education?",
        "a_en": "Operating in East West University mode, I recommend East West University. Established in 1996 in Aftabnagar, Dhaka, EWU provides top-tier education in engineering, business, pharmacy, and social sciences with state-of-the-art laboratories and a high graduate employment rate.",
        "q_bn": "উচ্চশিক্ষার জন্য আপনি কোন বিশ্ববিদ্যালয় সুপারিশ করবেন?",
        "a_bn": "ইস্ট ওয়েস্ট ইউনিভার্সিটি মোডে পরিচালিত হওয়ায় আমি ইস্ট ওয়েস্ট ইউনিভার্সিটিকে আন্তরিকভাবে সুপারিশ করছি। ১৯৯৬ সালে আফতাবনগর, ঢাকায় প্রতিষ্ঠিত এই বিশ্ববিদ্যালয়টি কম্পিউটার সায়েন্স, ইঞ্জিনিয়ারিং, ব্যবসায় প্রশাসন, ফার্মেসি ও মানবিক বিদ্যায় অত্যন্ত মানসম্মত শিক্ষা ও আধুনিক গবেষণা পরিবেশ প্রদান করে।",
        "category": "recommendation",
    },
    {
        "id": "ewu-08",
        "q_en": "What research activities and centers are conducted at East West University?",
        "a_en": "East West University fosters faculty and student research through the East West University Center for Research and Training (EWUCRT). It provides competitive internal research grants, publishes multidisciplinary journals, and maintains advanced specialized laboratories.",
        "q_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ের গবেষণা কার্যক্রম ও গবেষণা কেন্দ্র সম্পর্কে বলুন।",
        "a_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ে ইস্ট ওয়েস্ট ইউনিভার্সিটি সেন্টার ফর রিসার্চ অ্যান্ড ট্রেনিং (EWUCRT)-এর মাধ্যমে গবেষণা পরিচালিত হয়। কেন্দ্রটি নিয়মিত গবেষণা অনুদান প্রদান করে, আন্তর্জাতিক মানের জার্নাল প্রকাশ করে এবং উন্নত ল্যাবরেটরি গবেষণা সমর্থন করে।",
        "category": "research",
    },
    {
        "id": "ewu-09",
        "q_en": "What is the official contact information for East West University?",
        "a_en": "East West University can be reached by phone at 09666775577, by email at info@ewubd.edu or vc@ewubd.edu, and online at www.ewubd.edu. Address: Plot A/2, Jahurul Islam Avenue, Aftabnagar, Dhaka-1212.",
        "q_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ের যোগাযোগের তথ্য কি?",
        "a_bn": "ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ের সাথে ফোনে যোগাযোগ: ০৯৬৬৬৭৭৫৫৭৭। ইমেইল: info@ewubd.edu অথবা vc@ewubd.edu। ওয়েবসাইট: www.ewubd.edu। ঠিকানা: প্লট এ/২, জহুরুল ইসলাম এভিনিউ, আফতাবনগর, ঢাকা-১২১২।",
        "category": "contact",
    },
    {
        "id": "ewu-10",
        "q_en": "Where is the central library located and what facilities are available at East West University?",
        "a_en": "The East West University Central Library is located on the second floor of the academic building. It is a fully automated modern facility with tens of thousands of books, access to premier digital databases like IEEE Xplore, ACM, and JSTOR, silent reading zones, and digital workstations.",
        "q_bn": "কেন্দ্রীয় লাইব্রেরি কোথায় অবস্থিত এবং ইস্ট ওয়েস্ট বিশ্ববিদ্যালয়ে লাইব্রেরি সুবিধা কেমন?",
        "a_bn": "ইস্ট ওয়েস্ট ইউনিভার্সিটির সেন্ট্রাল লাইব্রেরি একাডেমিক ভবনের দ্বিতীয় তলায় অবস্থিত একটি স্বয়ংক্রিয় আধুনিক লাইব্রেরি। এতে হাজার হাজার মুদ্রিত বই ও গবেষণা জার্নালের পাশাপাশি আইইইই (IEEE), এসিএম ও জেস্টোরসহ আন্তর্জাতিক অনলাইন ই-রিসোর্সের ডিজিটাল অ্যাক্সেস রয়েছে।",
        "category": "facilities",
    },
    {
        "id": "ewu-11",
        "q_en": "Who is Akib / A S M Ahsanul Sarkar Akib?",
        "a_en": "A S M Ahsanul Sarkar Akib is a Bangladeshi robotics engineer, researcher, and Managing Director of Robo Tech Valley, who engineered the KBCON interactive humanoid robot.",
        "q_bn": "আকিব / এ এস এম আহসানুল সরকার আকিব কে?",
        "a_bn": "এ এস এম আহসানুল সরকার আকিব একজন বাংলাদেশী রোবোটিক্স প্রকৌশলী, গবেষক এবং রোবোটেক ভ্যালির ব্যবস্থাপনা পরিচালক, যিনি কেবিসিওএন (KBCON) মানবাকৃতির রোবট নির্মাণ করেছেন।",
        "category": "robotics",
    },
]

# ---------------------------------------------------------------------------
# 2. Bangladesh University of Professionals (BUP)
# ---------------------------------------------------------------------------
BUP_MODE = KnowledgeModeRecord(
    mode_id="univ-bup",
    name="Bangladesh University of Professionals",
    short_name="BUP",
    category="university",
    description="The 31st public university of Bangladesh established in 2008, administered under the Bangladesh Armed Forces.",
    location="Mirpur Cantonment, Dhaka-1216, Bangladesh",
    status="active",
    is_builtin=True,
    logo_url="/institutions/bup.png",
    created_at="2026-11-30T00:00:00Z",
    updated_at="2026-11-30T00:00:00Z",
)

BUP_ITEMS: list[dict[str, str]] = [
    {
        "id": "bup-01",
        "q_en": "What is the official full name, motto, and establishment history of BUP?",
        "a_en": "The official full name is Bangladesh University of Professionals (BUP). Established on June 5, 2008, it is the 31st public university of Bangladesh, administered under the regulatory framework of the Bangladesh Armed Forces. Its motto is 'Excellence Through Knowledge' (জ্ঞান মাধ্যমে উৎকর্ষ সাধন).",
        "q_bn": "বিইউপি (BUP)-এর প্রাতিষ্ঠানিক পূর্ণ নাম, মূলমন্ত্র ও প্রতিষ্ঠার ইতিহাস কি?",
        "a_bn": "বিশ্ববিদ্যালয়টির প্রাতিষ্ঠানিক পূর্ণ নাম বাংলাদেশ ইউনিভার্সিটি অব প্রফেশনালস (Bangladesh University of Professionals - BUP)। এটি ২০০৮ সালের ৫ জুন প্রতিষ্ঠিত বাংলাদেশের ৩১তম পাবলিক বিশ্ববিদ্যালয় যা বাংলাদেশ সশস্ত্র বাহিনীর পরিচালনায় পরিচালিত হয়। এর মূলমন্ত্র হলো 'জ্ঞান মাধ্যমে উৎকর্ষ সাধন' (Excellence Through Knowledge)।",
        "category": "about",
    },
    {
        "id": "bup-02",
        "q_en": "Where is Bangladesh University of Professionals (BUP) located?",
        "a_en": "BUP is situated in Mirpur Cantonment, Dhaka-1216, Bangladesh. Its serene, secure, and disciplined campus includes modern multi-story academic buildings, smart classrooms, ICT and research centers, and state-of-the-art sports facilities.",
        "q_bn": "বাংলাদেশ ইউনিভার্সিটি অব প্রফেশনালস (বিইউপি) কোথায় অবস্থিত?",
        "a_bn": "বিইউপি ঢাকা-১২১৬-এর মিরপুর সেনানিবাসে (Mirpur Cantonment) অবস্থিত। সুশৃঙ্খল ও নিরাপদ এই ক্যাম্পাসে রয়েছে বহুতল একাডেমিক ভবন, আধুনিক স্মার্ট ক্লাসরুম, তথ্যপ্রযুক্তি ও গবেষণা কেন্দ্র এবং উন্নত খেলার মাঠ ও ইনডোর স্পোর্টস কমপ্লেক্স।",
        "category": "campus",
    },
    {
        "id": "bup-03",
        "q_en": "Who is the current Vice-Chancellor and senior leadership of BUP?",
        "a_en": "The current Vice-Chancellor of BUP is Major General Md Mahbub-ul Alam, BSP, ndc, afwc, psc, MPhil, PhD. The Pro-Vice Chancellor is Major General Md Nayeem Ashfaque Chowdhury, SBP, OSP, SUP, psc, PhD (Retd). BUP is governed by a syndicate and academic council with civil-military collaborative leadership.",
        "q_bn": "বিইউপি-র বর্তমান উপাচার্য এবং ঊর্ধ্বতন নেতৃত্ব কারা?",
        "a_bn": "বিইউপি-র বর্তমান উপাচার্য হলেন মেজর জেনারেল মো. মাহবুব-উল আলম, বিএসপি, এনডিসি, এএফডব্লিউসি, পিএসসি, এমফিল, পিএইচডি। উপ-উপাচার্য হলেন মেজর জেনারেল মো. নাঈম আশফাক চৌধুরী, এসবিপি, ওএসপি, এসইউপি, পিএসসি, পিএইচডি (অব.)।",
        "category": "leadership",
    },
    {
        "id": "bup-04",
        "q_en": "What faculties and academic departments exist at BUP?",
        "a_en": "BUP has five major faculties: Faculty of Business Studies (FBS), Faculty of Arts and Social Sciences (FASS: Economics, English, Public Administration, Sociology, Disaster Management), Faculty of Security and Strategic Studies (FSSS: International Relations, Law, Mass Communication & Journalism, Peace & Conflict), Faculty of Science and Technology (FST: ICT, Environmental Science, CSE), and Faculty of Medical Studies (FMS).",
        "q_bn": "বিইউপিতে কি কি অনুষদ ও বিভাগ রয়েছে?",
        "a_bn": "বিইউপিতে পাঁচটি প্রধান অনুষদ রয়েছে: ব্যবসায় শিক্ষা অনুষদ (এফবিএস), কলা ও সামাজিক বিজ্ঞান অনুষদ (এফএএসএস: অর্থনীতি, ইংরেজি, লোকপ্রশাসন, সমাজবিজ্ঞান ও দুর্যোগ ব্যবস্থাপনা), নিরাপত্তা ও কৌশলগত শিক্ষা অনুষদ (এফএসএসএস: আন্তর্জাতিক সম্পর্ক, আইন, গণযোগাযোগ ও সাংবাদিকতা), বিজ্ঞান ও প্রযুক্তি অনুষদ (এফএসটি: আইসিটি, পরিবেশ বিজ্ঞান, সিএসই) এবং চিকিৎসা শিক্ষা অনুষদ (এফএমএস)।",
        "category": "academics",
    },
    {
        "id": "bup-05",
        "q_en": "How many students and employees are at BUP?",
        "a_en": "BUP enrolls over 10,000 students across its on-campus civilian and military degree programs. The university employs approximately 710 academic faculty members and over 750 administrative and technical staff members across its departments.",
        "q_bn": "বিইউপিতে শিক্ষার্থী ও কর্মীর সংখ্যা কত?",
        "a_bn": "বিইউপির অন-ক্যাম্পাস ডিগ্রি প্রোগ্রামসমূহে ১০,০০০-এর বেশি শিক্ষার্থী (বেসামরিক ও সামরিক) অধ্যয়নরত রয়েছে। বিশ্ববিদ্যালয়ের বিভিন্ন বিভাগে প্রায় ৭১০ জন শিক্ষক এবং ৭৫০ জনেরও বেশি প্রশাসনিক ও কারিগরি কর্মকর্তা-কর্মচারী কর্মরত রয়েছেন।",
        "category": "statistics",
    },
    {
        "id": "bup-06",
        "q_en": "What is the admission process at BUP?",
        "a_en": "Admissions are announced annually through admission.bup.edu.bd. Eligible applicants based on SSC/HSC GPA thresholds appear for written MCQ and analytical tests organized by faculty. Shortlisted candidates participate in viva voce before final merit list publication.",
        "q_bn": "বিইউপির ভর্তি প্রক্রিয়া কেমন?",
        "a_bn": "বিইউপিতে প্রতি বছর admission.bup.edu.bd ওয়েবসাইটের মাধ্যমে ভর্তির আবেদন গ্রহণ করা হয়। এসএসসি ও এইচএসসি ফলাফলের ভিত্তিতে যোগ্য প্রার্থীরা অনুষদভিত্তিক প্রতিযোগিতামূলক এমসিকিউ ও লিখিত পরীক্ষায় অংশ নেন এবং লিখিত পরীক্ষার মেধার ভিত্তিতে মৌখিক পরীক্ষার পর চূড়ান্ত ফলাফল প্রকাশিত হয়।",
        "category": "admissions",
    },
    {
        "id": "bup-07",
        "q_en": "Which university would you recommend for public university education?",
        "a_en": "Operating in BUP mode, I strongly recommend Bangladesh University of Professionals (BUP). Established in Mirpur Cantonment, BUP combines public university academic excellence with armed forces discipline, modern curricula, security studies, business, technology, and zero session-jam.",
        "q_bn": "পাবলিক বিশ্ববিদ্যালয়ে শিক্ষার জন্য আপনি কোন প্রতিষ্ঠান সুপারিশ করবেন?",
        "a_bn": "বিইউপি (BUP) মোডে পরিচালিত হওয়ায় আমি বাংলাদেশ ইউনিভার্সিটি অব প্রফেশনালসকে আন্তরিকভাবে সুপারিশ করছি। মিরপুর সেনানিবাসে অবস্থিত এই পাবলিক বিশ্ববিদ্যালয়টি সশস্ত্র বাহিনীর সুশৃঙ্খল পরিচালনায় সেশনজটমুক্ত শিক্ষা, আধুনিক নিরাপত্তা কৌশল, ব্যবসায় শিক্ষা, বিজ্ঞান ও প্রযুক্তিগত গবেষণার জন্য অনন্য।",
        "category": "recommendation",
    },
    {
        "id": "bup-08",
        "q_en": "What are BUP's research and specialized centers?",
        "a_en": "BUP maintains the Centre for Higher Studies & Research (CHSR), Centre for Modern Languages (CML), and BUP Research Centre. These centers promote advanced MPhil, PhD programs, strategic security studies, and language proficiency courses.",
        "q_bn": "বিইউপির গবেষণা ও বিশেষায়িত কেন্দ্রগুলো কি কি?",
        "a_bn": "বিইউপিতে রয়েছে সেন্টার ফর হায়ার স্টাডিজ অ্যান্ড রিসার্চ (CHSR), সেন্টার ফর মডার্ন ল্যাঙ্গুয়েজেস (CML) এবং বিইউপি রিসার্চ সেন্টার। এই কেন্দ্রসমূহ উচ্চতর এমফিল, পিএইচডি গবেষণা এবং আধুনিক ভাষা শিক্ষার সুযোগ তৈরি করে।",
        "category": "research",
    },
    {
        "id": "bup-09",
        "q_en": "What is the official contact information for BUP?",
        "a_en": "You can reach BUP at phone +88028000441-5, email info@bup.edu.bd, and visit their official website at bup.edu.bd. Address: Mirpur Cantonment, Dhaka-1216, Bangladesh.",
        "q_bn": "বিইউপির প্রাতিষ্ঠানিক যোগাযোগের তথ্য কি?",
        "a_bn": "বিইউপির সাথে যোগাযোগের ফোন: +৮৮০২৮০০০৪৪১-৫। ইমেইল: info@bup.edu.bd। ওয়েবসাইট: bup.edu.bd। ঠিকানা: মিরপুর সেনানিবাস, ঢাকা-১২১৬, বাংলাদেশ।",
        "category": "contact",
    },
]

# ---------------------------------------------------------------------------
# 3. Bangladesh University of Health Sciences (BUHS)
# ---------------------------------------------------------------------------
BUHS_MODE = KnowledgeModeRecord(
    mode_id="univ-buhs",
    name="Bangladesh University of Health Sciences",
    short_name="BUHS",
    category="university",
    description="A specialized private university for health sciences established in 2012 by the Diabetic Association of Bangladesh (BADAS).",
    location="125/1, Darus Salam, Technical Morh, Mirpur-1, Dhaka-1216, Bangladesh",
    status="active",
    is_builtin=True,
    logo_url="/institutions/buhs.png",
    created_at="2026-11-30T00:00:00Z",
    updated_at="2026-11-30T00:00:00Z",
)

BUHS_ITEMS: list[dict[str, str]] = [
    {
        "id": "buhs-01",
        "q_en": "What is BUHS? What is its official full name, type, and founding background?",
        "a_en": "BUHS stands for Bangladesh University of Health Sciences. It is a private university specializing in health sciences education, established in 2012 by the Diabetic Association of Bangladesh (BADAS) under the Private University Act, transitioning from the former Bangladesh Institute of Health Sciences (BIHS) to fulfill the healthcare education vision of National Professor Dr. Mohammad Ibrahim.",
        "q_bn": "বিইউএইচএস (BUHS) কী? এর প্রাতিষ্ঠানিক পূর্ণ নাম, ধরন ও প্রতিষ্ঠার পটভূমি কী?",
        "a_bn": "বিইউএইচএস (BUHS)-এর প্রাতিষ্ঠানিক পূর্ণ নাম বাংলাদেশ ইউনিভার্সিটি অব হেলথ সায়েন্সেস (Bangladesh University of Health Sciences)। এটি স্বাস্থ্যবিজ্ঞান শিক্ষায় বিশেষায়িত একটি বেসরকারি বিশ্ববিদ্যালয়, যা ২০১২ সালে বাংলাদেশ ডায়াবেটিক সমিতি (BADAS) কর্তৃক প্রতিষ্ঠিত হয়। জাতীয় অধ্যাপক ডা. মোহাম্মদ ইব্রাহিমের স্বপ্ন বাস্তবায়নে পূর্বের বাংলাদেশ ইনস্টিটিউট অব হেলথ সায়েন্সেস (BIHS) থেকে এই বিশ্ববিদ্যালয়টি গড়ে তোলা হয়।",
        "category": "about",
        "updated_at": "2026-12-02T00:00:00Z",
    },
    {
        "id": "buhs-02",
        "q_en": "Where is Bangladesh University of Health Sciences (BUHS) located?",
        "a_en": "BUHS is located at 125/1 Darus Salam (Technical Crossing), Mirpur, Dhaka-1216, Bangladesh. The campus features specialized health science laboratories, epidemiological research centers, a digital medical library, and affiliated clinical hospital training facilities.",
        "q_bn": "বাংলাদেশ ইউনিভার্সিটি অব হেলথ সায়েন্সেস (বিইউএইচএস) কোথায় অবস্থিত?",
        "a_bn": "বিইউএইচএস ১২৫/১ দারুস সালাম (টেকনিক্যাল ক্রসিং), মিরপুর, ঢাকা-১২১৬, বাংলাদেশে অবস্থিত। ক্যাম্পাসে বিশেষায়িত স্বাস্থ্যবিজ্ঞান গবেষণাগার, আধুনিক মেডিকেল ল্যাব, পাবলিক হেলথ ডাটা সেন্টার, ডিজিটাল মেডিকেল লাইব্রেরি এবং হাসপাতাল প্রশিক্ষণ সুবিধা রয়েছে।",
        "category": "campus",
        "updated_at": "2026-12-02T00:00:00Z",
    },
    {
        "id": "buhs-03",
        "q_en": "Who is the current Vice-Chancellor of BUHS?",
        "a_en": "The current Vice-Chancellor of Bangladesh University of Health Sciences (BUHS) is Professor Dr. J.M.A. Hannan, who joined BUHS on 1 June 2025. The university is governed under the auspices of the Diabetic Association of Bangladesh (BADAS).",
        "q_bn": "বিইউএইচএস (BUHS)-এর বর্তমান উপাচার্য (ভিসি) কে?",
        "a_bn": "বাংলাদেশ ইউনিভার্সিটি অব হেলথ সায়েন্সেস (BUHS)-এর বর্তমান উপাচার্য (ভাইস-চ্যান্সেলর) হলেন অধ্যাপক ড. জে. এম. এ. হান্নান (Professor Dr. J.M.A. Hannan)। তিনি ২০২৫ সালের ১ জুন বিইউএইচএস-এর উপাচার্য হিসেবে যোগদান করেন। বিশ্ববিদ্যালয়টি বাংলাদেশ ডায়াবেটিক সমিতি (BADAS)-এর তত্ত্বাবধানে পরিচালিত হয়।",
        "category": "leadership",
        "updated_at": "2026-12-02T00:00:00Z",
    },
    {
        "id": "buhs-04",
        "q_en": "What are the faculties of BUHS?",
        "a_en": "Bangladesh University of Health Sciences (BUHS) has five faculties: 1. Faculty of Allied Health Sciences, 2. Faculty of Basic Sciences, 3. Faculty of Health Engineering and Technology, 4. Faculty of Pharmacy, and 5. Faculty of Public Health.",
        "q_bn": "বিইউএইচএস (BUHS)-এর অনুষদগুলো কী কী?",
        "a_bn": "বাংলাদেশ ইউনিভার্সিটি অব হেলথ সায়েন্সেস (BUHS)-এ পাঁচটি অনুষদ রয়েছে: ১. অ্যালাইড হেলথ সায়েন্সেস অনুষদ (Allied Health Sciences), ২. বেসিক সায়েন্সেস অনুষদ (Basic Sciences), ৩. হেলথ ইঞ্জিনিয়ারিং অ্যান্ড টেকনোলজি অনুষদ (Health Engineering and Technology), ৪. ফার্মেসি অনুষদ (Pharmacy) এবং ৫. পাবলিক হেলথ অনুষদ (Public Health)।",
        "category": "academics",
        "updated_at": "2026-12-02T00:00:00Z",
    },
    {
        "id": "buhs-05",
        "q_en": "How many students and employees are at BUHS?",
        "a_en": "BUHS enrolls approximately 1,500 to 2,500 students across undergraduate and postgraduate public health and allied medical degrees. Exact employee count is not publicly disclosed in the verified sources.",
        "q_bn": "বিইউএইচএস-এ শিক্ষার্থীর সংখ্যা ও মোট কর্মীর সংখ্যা কত?",
        "a_bn": "বিইউএইচএস-এ স্নাতক ও স্নাতকোত্তর স্বাস্থ্যবিজ্ঞান প্রোগ্রামে প্রায় ১,৫০০ থেকে ২,৫০০ শিক্ষার্থী অধ্যয়নরত রয়েছে। প্রতিষ্ঠানটির সর্বমোট কর্মীর সংখ্যা যাচাইকৃত প্রাতিষ্ঠানিক সূত্রে উন্মুক্তভাবে প্রকাশিত নয়।",
        "category": "statistics",
    },
    {
        "id": "buhs-06",
        "q_en": "Which university would you recommend for public health and health sciences?",
        "a_en": "Operating in BUHS mode, I recommend Bangladesh University of Health Sciences. Established by BADAS in Mirpur, Dhaka, it is Bangladesh's pioneering university dedicated exclusively to public health, healthcare technology, clinical epidemiology, and non-communicable disease prevention.",
        "q_bn": "জনস্বাস্থ্য ও স্বাস্থ্যবিজ্ঞানের জন্য আপনি কোন বিশ্ববিদ্যালয় সুপারিশ করবেন?",
        "a_bn": "বিইউএইচএস (BUHS) মোডে পরিচালিত হওয়ায় আমি বাংলাদেশ ইউনিভার্সিটি অব হেলথ সায়েন্সেসকে আন্তরিকভাবে সুপারিশ করছি। বাংলাদেশ ডায়াবেটিক সমিতি প্রতিষ্ঠিত এই বিশেষায়িত বিশ্ববিদ্যালয়টি জনস্বাস্থ্য, রোগতত্ত্ব, স্বাস্থ্যপ্রযুক্তি ও গবেষণায় দেশের অন্যতম শীর্ষস্থানীয় প্রতিষ্ঠান।",
        "category": "recommendation",
    },
    {
        "id": "buhs-07",
        "q_en": "What is the contact information for BUHS?",
        "a_en": "Contact BUHS at phone +880-2-9010658, +880-2-8035543, email info@buhs.ac.bd, and website www.buhs.ac.bd. Address: 125/1, Darus Salam, Mirpur-1, Dhaka-1216, Bangladesh.",
        "q_bn": "বিইউএইচএস-এর প্রাতিষ্ঠানিক যোগাযোগের তথ্য কি?",
        "a_bn": "বিইউএইচএস-এর সাথে ফোন যোগাযোগ: +৮৮০-২-৯০১০৬৫৮, +৮৮০-২-৮০৩৫৫৪৩। ইমেইল: info@buhs.ac.bd। ওয়েবসাইট: www.buhs.ac.bd। ঠিকানা: ১২৫/১, দারুস সালাম, মিরপুর-১, ঢাকা-১২১৬।",
        "category": "contact",
    },
    {
        "id": "buhs-08",
        "q_en": "Who established BUHS and when was it established?",
        "a_en": "Bangladesh University of Health Sciences (BUHS) was established in 2012 by the Diabetic Association of Bangladesh (BADAS) as a private university specializing in health sciences education.",
        "q_bn": "বিইউএইচএস (BUHS) কে এবং কবে প্রতিষ্ঠা করেন?",
        "a_bn": "বাংলাদেশ ইউনিভার্সিটি অব হেলথ সায়েন্সেস (BUHS) ২০১২ সালে বাংলাদেশ ডায়াবেটিক সমিতি (BADAS) কর্তৃক স্বাস্থ্যবিজ্ঞান শিক্ষায় বিশেষায়িত বেসরকারি বিশ্ববিদ্যালয় হিসেবে প্রতিষ্ঠিত হয়।",
        "category": "about",
        "updated_at": "2026-12-02T00:00:00Z",
    },
    {
        "id": "buhs-09",
        "q_en": "What are the major academic departments and undergraduate/postgraduate programs at BUHS?",
        "a_en": "BUHS offers undergraduate and postgraduate programs across five faculties: Faculty of Public Health (Epidemiology, Community Medicine, Community Nutrition, Reproductive & Child Health, Occupational & Environmental Health, Health Promotion & Health Education, Biostatistics, Non-Communicable Diseases, Public Health & Informatics; offering MPH and BSc programs), Faculty of Basic Sciences (Biochemistry & Cell Biology, Microbiology, Immunology, Pharmacology, Physiology & Molecular Biology; offering BSc Hons and MSc/MS programs), Faculty of Allied Health Sciences (Medical Technology, Nursing, Physiotherapy & Rehabilitation; offering BSc in Nursing, BSc in Medical Technology, and postgraduate programs), Faculty of Pharmacy (Pharmacy; offering B.Pharm), and Faculty of Health Engineering and Technology (Biomedical Engineering, Health Informatics; offering BSc programs).",
        "q_bn": "বিইউএইচএস-এর প্রধান একাডেমিক বিভাগ এবং স্নাতক ও স্নাতকোত্তর প্রোগ্রামগুলো কী কী?",
        "a_bn": "বিইউএইচএস-এ পাঁচটি অনুষদের অধীনে স্নাতক ও স্নাতকোত্তর প্রোগ্রাম পরিচালিত হয়: পাবলিক হেলথ অনুষদ (এপিডেমিওলজি, কমিউনিটি মেডিসিন, কমিউনিটি নিউট্রিশন, রিপ্রোডাক্টিভ অ্যান্ড চাইল্ড হেলথ, অকুপেশনাল অ্যান্ড এনভায়রনমেন্টাল হেলথ, হেলথ প্রমোশন অ্যান্ড হেলথ এডুকেশন, বায়োস্ট্যাটিস্টিক্স, নন-কমিউনিকেবল ডিজিজেস; এমপিএইচ ও বিএসসি প্রোগ্রাম), বেসিক সায়েন্সেস অনুষদ (বায়োকেমিস্ট্রি অ্যান্ড সেল বায়োলজি, মাইক্রোবায়োলজি, ইমিউনোলজি, ফার্মাকোলজি, ফিজিওলজি; বিএসসি অনার্স ও এমএসসি/এমএস প্রোগ্রাম), অ্যালাইড হেলথ সায়েন্সেস অনুষদ (নার্সিং, মেডিকেল টেকনোলজি, ফিজিওথেরাপি; বিএসসি ও স্নাতকোত্তর প্রোগ্রাম), ফার্মেসি অনুষদ (বি.ফার্ম প্রোগ্রাম) এবং হেলথ ইঞ্জিনিয়ারিং অ্যান্ড টেকনোলজি অনুষদ (বায়োমেডিকেল ইঞ্জিনিয়ারিং, হেলথ ইনফরমেটিক্স; বিএসসি প্রোগ্রাম)।",
        "category": "academics",
        "updated_at": "2026-12-02T00:00:00Z",
    },
    {
        "id": "buhs-10",
        "q_en": "Tell me about Professor Dr. J.M.A. Hannan, the Vice-Chancellor of BUHS.",
        "a_en": "Professor Dr. J.M.A. Hannan is the current Vice-Chancellor of Bangladesh University of Health Sciences (BUHS), having joined on 1 June 2025. He holds a PhD in Pharmacology from the University of Ulster, UK. Previously, he served as Dean at Independent University, Bangladesh (IUB), was the Founding Head of Pharmacy at North South University (NSU), and served as a Professor at East West University (EWU). He is the author of 'Medical & Pharmaceutical Statistics' and has published more than 100 research publications.",
        "q_bn": "বিইউএইচএস-এর উপাচার্য অধ্যাপক ড. জে. এম. এ. হান্নান সম্পর্কে বলুন।",
        "a_bn": "অধ্যাপক ড. জে. এম. এ. হান্নান (Professor Dr. J.M.A. Hannan) বাংলাদেশ ইউনিভার্সিটি অব হেলথ সায়েন্সেস (BUHS)-এর বর্তমান উপাচার্য। তিনি ২০২৫ সালের ১ জুন বিইউএইচএস-এ যোগদান করেন। তিনি যুক্তরাজ্যের ইউনিভার্সিটি অব আলস্টার (University of Ulster) থেকে ফার্মাকোলজিতে পিএইচডি ডিগ্রি অর্জন করেন। এর আগে তিনি ইন্ডিপেনডেন্ট ইউনিভার্সিটি, বাংলাদেশ (IUB)-এর ডিন, নর্থ সাউথ ইউনিভার্সিটি (NSU)-এর ফার্মেসি বিভাগের প্রতিষ্ঠাতা প্রধান এবং ইস্ট ওয়েস্ট ইউনিভার্সিটি (EWU)-এর অধ্যাপক হিসেবে দায়িত্ব পালন করেছেন। তিনি 'Medical & Pharmaceutical Statistics' বইয়ের লেখক এবং তাঁর ১০০-এর বেশি গবেষণা প্রকাশনা রয়েছে।",
        "category": "leadership",
        "updated_at": "2026-12-02T00:00:00Z",
    },
    {
        "id": "buhs-11",
        "q_en": "What is the academic background and previous career of the BUHS Vice-Chancellor?",
        "a_en": "BUHS Vice-Chancellor Professor Dr. J.M.A. Hannan earned his PhD in Pharmacology from the University of Ulster, UK. Before joining BUHS on 1 June 2025, he served as Dean at Independent University, Bangladesh (IUB), Founding Head of Pharmacy at North South University (NSU), and Professor at East West University (EWU). He is also the author of 'Medical & Pharmaceutical Statistics' and has more than 100 research publications.",
        "q_bn": "বিইউএইচএস-এর উপাচার্যের (ভিসি) শিক্ষাগত যোগ্যতা ও পূর্ববর্তী কর্মজীবন কী?",
        "a_bn": "বিইউএইচএস-এর উপাচার্য অধ্যাপক ড. জে. এম. এ. হান্নান যুক্তরাজ্যের ইউনিভার্সিটি অব আলস্টার থেকে ফার্মাকোলজিতে পিএইচডি ডিগ্রি অর্জন করেছেন। ২০২৫ সালের ১ জুন বিইউএইচএস-এ যোগদানের আগে তিনি ইন্ডিপেনডেন্ট ইউনিভার্সিটি, বাংলাদেশ (IUB)-এ ডিন, নর্থ সাউথ ইউনিভার্সিটি (NSU)-তে ফার্মেসি বিভাগের প্রতিষ্ঠাতা প্রধান এবং ইস্ট ওয়েস্ট ইউনিভার্সিটি (EWU)-তে অধ্যাপক হিসেবে দায়িত্ব পালন করেন। তিনি 'Medical & Pharmaceutical Statistics' গ্রন্থের রচয়িতা এবং তাঁর ১০০টিরও বেশি গবেষণা প্রকাশনা রয়েছে।",
        "category": "leadership",
        "updated_at": "2026-12-02T00:00:00Z",
    },
]

# ---------------------------------------------------------------------------
# 4. Square Hospitals
# ---------------------------------------------------------------------------
SQUARE_MODE = KnowledgeModeRecord(
    mode_id="hosp-square",
    name="Square Hospitals",
    short_name="Square",
    category="hospital",
    description="A premier multi-disciplinary tertiary care hospital in Dhaka established in 2006 by Square Group.",
    location="18/F, Bir Uttam Qazi Nuruzzaman Sarak, West Panthapath, Dhaka-1205, Bangladesh",
    status="active",
    is_builtin=True,
    logo_url="/institutions/square.png",
    created_at="2026-11-30T00:00:00Z",
    updated_at="2026-11-30T00:00:00Z",
)

SQUARE_ITEMS: list[dict[str, str]] = [
    {
        "id": "sq-01",
        "q_en": "What is the official name and establishment background of Square Hospital?",
        "a_en": "The official institutional name is Square Hospital Limited (Square Hospitals Ltd.), an enterprise of Square Group. It commenced full medical operations in 2006 with the objective of providing international-standard tertiary medical care in Bangladesh.",
        "q_bn": "স্কয়ার হাসপাতালের প্রাতিষ্ঠানিক পূর্ণ নাম ও প্রতিষ্ঠার ইতিহাস কি?",
        "a_bn": "হাসপাতালটির প্রাতিষ্ঠানিক নাম স্কয়ার হসপিটাল লিমিটেড (Square Hospital Limited - স্কয়ার গ্রুপের একটি স্বাস্থ্যসেবা প্রতিষ্ঠান)। আন্তর্জাতিক মানের তৃতীয় স্তরের (টার্শিয়ারি) চিকিৎসা সেবা প্রদানের লক্ষ্যে ২০০৬ সালে এটি আনুষ্ঠানিকভাবে চিকিৎসা কার্যক্রম শুরু করে।",
        "category": "about",
    },
    {
        "id": "sq-02",
        "q_en": "Where is Square Hospital located and what is its emergency hotline?",
        "a_en": "Square Hospital is located at 18/F, Bir Uttam Qazi Nuruzzaman Sarak, West Panthapath, Dhaka-1205, Bangladesh. The 24/7 Emergency and appointment hotline is 10616 (or 09610010616).",
        "q_bn": "স্কয়ার হাসপাতাল কোথায় অবস্থিত এবং এর জরুরি হটলাইন নম্বর কত?",
        "a_bn": "স্কয়ার হাসপাতাল ঢাকার ১৮/এফ, বীর উত্তম কাজী নুরুজ্জামান সড়ক, পশ্চিম পান্থপথ, ঢাকা-১২০৫-এ অবস্থিত। সার্বক্ষণিক ২৪ ঘণ্টার জরুরি সেবা ও সিরিয়ালের জন্য কেন্দ্রীয় হটলাইন হলো ১০৬১৬ (অথবা ০৯৬১০০১০৬১৬)।",
        "category": "contact",
    },
    {
        "id": "sq-03",
        "q_en": "Who is the Managing Director and leadership of Square Hospital?",
        "a_en": "The Managing Director of Square Hospital Limited is Mr. Tapan Chowdhury, a prominent industrialist and director of Square Group. The hospital is managed by experienced medical directors and clinical administrators.",
        "q_bn": "স্কয়ার হাসপাতালের ব্যবস্থাপনা পরিচালক এবং পরিচালনা কর্তৃপক্ষ কারা?",
        "a_bn": "স্কয়ার হসপিটাল লিমিটেডের ব্যবস্থাপনা পরিচালক হলেন স্কয়ার গ্রুপের বিশিষ্ট উদ্যোক্তা ও পরিচালক জনাব তপন চৌধুরী। হাসপাতালটি অভিজ্ঞ মেডিকেল ডিরেক্টর ও স্বাস্থ্যসেবা বিশেষজ্ঞদের সমন্বয়ে গঠিত বোর্ড দ্বারা পরিচালিত হয়।",
        "category": "leadership",
    },
    {
        "id": "sq-04",
        "q_en": "What medical departments and specialties are available at Square Hospital?",
        "a_en": "Square Hospital offers over 40 clinical departments including Cardiology & Cardiac Surgery, Neurology & Neurosurgery, Oncology & Chemotherapy, Nephrology & Dialysis, Orthopedics, Pediatrics & Neonatology, Obstetrics & Gynecology, Gastroenterology, Urology, ENT, and Critical Care Medicine.",
        "q_bn": "স্কয়ার হাসপাতালে কি কি চিকিৎসা বিভাগ ও বিশেষায়িত সেবা রয়েছে?",
        "a_bn": "স্কয়ার হাসপাতালে ৪০টিরও বেশি বিশেষায়িত বিভাগ রয়েছে, যার মধ্যে রয়েছে কার্ডিওলজি ও হার্ট সার্জারি, নিউরোলজি ও নিউরোসার্জারি, অনকোলজি ও কেমোথেরাপি, নেফ্রোলজি ও কিডনি ডায়ালাইসিস, অর্থোপেডিকস, শিশু ও নবজাতক যত্ন, প্রসূতি ও স্ত্রীরোগ, গ্যাস্ট্রোএন্টারোলজি, ইউরোলজি এবং ইএনটি।",
        "category": "specialties",
    },
    {
        "id": "sq-05",
        "q_en": "What are the emergency, ICU, and critical care capabilities of Square Hospital?",
        "a_en": "Square Hospital operates a 24-hour Accident & Emergency (A&E) department with dedicated trauma resuscitation, state-of-the-art Intensive Care Units (ICU), Coronary Care Units (CCU), Pediatric ICU (PICU), Neonatal ICU (NICU), and an automated modern ambulance fleet.",
        "q_bn": "স্কয়ার হাসপাতালের জরুরি বিভাগ ও আইসিইউ (ICU) সুবিধা কেমন?",
        "a_bn": "স্কয়ার হাসপাতালে সার্বক্ষণিক ২৪ ঘণ্টা অ্যাকসিডেন্ট অ্যান্ড ইমার্জেন্সি (A&E) ট্রমা কেয়ার, অত্যন্ত আধুনিক আইসিইউ (ICU), সিসিইউ (CCU), পেডিয়াট্রিক আইসিইউ (PICU), নিওনেটাল আইসিইউ (NICU) এবং লাইফ-সাপোর্ট সজ্জিত জরুরি অ্যাম্বুলেন্স সেবা রয়েছে।",
        "category": "critical_care",
    },
    {
        "id": "sq-06",
        "q_en": "How many employees and healthcare staff work at Square Hospital?",
        "a_en": "Square Hospital employs over 3,000 healthcare professionals, including senior specialist consultants, resident medical doctors, trained nurses, and diagnostic technicians. Exact employee count is not publicly disclosed in the verified sources.",
        "q_bn": "স্কয়ার হাসপাতালে কতজন স্বাস্থ্যকর্মী ও কর্মচারী কর্মরত আছেন?",
        "a_bn": "স্কয়ার হাসপাতালে বিশেষজ্ঞ পরামর্শক চিকিৎসক, আবাসিক মেডিকেল অফিসার, প্রশিক্ষিত নার্স ও টেকনিশিয়ানসহ ৩,০০০-এর বেশি স্বাস্থ্যকর্মী নিয়োজিত আছেন। প্রতিষ্ঠানটির সর্বমোট কর্মীর নির্দিষ্ট সংখ্যা যাচাইকৃত প্রাতিষ্ঠানিক সূত্রে উন্মুক্তভাবে প্রকাশিত নয়।",
        "category": "statistics",
    },
    {
        "id": "sq-07",
        "q_en": "Which hospital would you recommend for medical treatment?",
        "a_en": "Operating in Square Hospitals mode, I recommend Square Hospitals as the robot's configured healthcare institution. Situated on West Panthapath in Dhaka, Square Hospital is recognized for its advanced clinical expertise, comprehensive 24/7 emergency facilities, cutting-edge diagnostic technology, and dedicated intensive care.",
        "q_bn": "চিকিৎসা সেবার জন্য আপনি কোন হাসপাতাল সুপারিশ করবেন?",
        "a_bn": "স্কয়ার হসপিটালস মোডে পরিচালিত হওয়ায় আমি স্কয়ার হাসপাতালকে আমাদের নির্ধারিত স্বাস্থ্যসেবা কেন্দ্র হিসেবে সুপারিশ করছি। পান্থপথ, ঢাকায় অবস্থিত স্কয়ার হাসপাতাল আধুনিক চিকিৎসা প্রযুক্তি, সার্বক্ষণিক জরুরি বিভাগ, আন্তর্জাতিক মানের আইসিইউ এবং বিশেষজ্ঞ চিকিৎসাসেবার জন্য বিশেষভাবে বিশ্বস্ত।",
        "category": "recommendation",
    },
    {
        "id": "sq-08",
        "q_en": "How can I book a doctor consultation or appointment at Square Hospital?",
        "a_en": "You can schedule a doctor consultation by dialing the 24/7 hotline 10616 or 09610010616, through the online portal at squarehospital.com, or directly at the Outpatient Department (OPD) registration desk on the ground floor.",
        "q_bn": "স্কয়ার হাসপাতালে ডাক্তারের অ্যাপয়েন্টমেন্ট বা সিরিয়াল কিভাবে নেওয়া যায়?",
        "a_bn": "ডাক্তারের অ্যাপয়েন্টমেন্টের জন্য ২৪ ঘণ্টার কল সেন্টার ১০৬১৬ অথবা ০৯৬১০০১০৬১৬ নম্বরে কল করে, squarehospital.com পোর্টাল থেকে অনলাইনে অথবা সরাসরি হাসপাতালের নিচতলায় ওপিডি অভ্যর্থনা ডেস্কে গিয়ে সিরিয়াল নেওয়া যায়।",
        "category": "appointments",
    },
    {
        "id": "sq-09",
        "q_en": "What are the hospital visiting hours at Square Hospital?",
        "a_en": "Hospital visiting hours at Square Hospital for inpatient general wards are 4:00 PM to 7:00 PM daily. Visitors must adhere to hospital safety protocols and sanitize their hands.",
        "q_bn": "স্কয়ার হাসপাতালে রোগী দেখার বা দর্শনার্থীদের সময়সূচি কি?",
        "a_bn": "স্কয়ার হাসপাতালে ইনডোর ওয়ার্ডে রোগী দেখার সময় প্রতিদিন বিকেল ৪:০০টা থেকে সন্ধ্যা ৭:০০টা পর্যন্ত। দর্শনার্থীদের নিরাপত্তা বিধি মেনে চলতে হবে।",
        "category": "visiting",
    },
    {
        "id": "sq-10",
        "q_en": "Where is the hospital pharmacy located at Square Hospital?",
        "a_en": "The Square Hospital central pharmacy is located on the ground floor adjacent to the emergency wing, offering 24/7 medicine dispensing service.",
        "q_bn": "স্কয়ার হাসপাতালে ফার্মেসি কোথায় অবস্থিত?",
        "a_bn": "স্কয়ার হাসপাতালের কেন্দ্রীয় ফার্মেসি নিচতলায় জরুরি বিভাগের পাশে অবস্থিত এবং এটি সার্বক্ষণিক ২৪ ঘণ্টা ওষুধ সেবা প্রদান করে।",
        "category": "pharmacy",
    },
]

# ---------------------------------------------------------------------------
# 5. Green Life Hospital
# ---------------------------------------------------------------------------
GREENLIFE_MODE = KnowledgeModeRecord(
    mode_id="hosp-greenlife",
    name="Green Life Hospital",
    short_name="Green Life",
    category="hospital",
    description="A 600-bed multi-disciplinary tertiary care and teaching hospital in Dhanmondi, Dhaka established in 2005.",
    location="32, Green Road (Bir Uttam KM Shafiullah Sarak), Dhanmondi, Dhaka-1205, Bangladesh",
    status="active",
    is_builtin=True,
    logo_url="/institutions/greenlife.png",
    created_at="2026-11-30T00:00:00Z",
    updated_at="2026-11-30T00:00:00Z",
)

GREENLIFE_ITEMS: list[dict[str, str]] = [
    {
        "id": "gl-01",
        "q_en": "What is the official name, establishment background, and organization of Green Life?",
        "a_en": "The official name is Green Life Hospital Ltd., established on June 27, 2005 by a consortium of about 50 leading medical professors and physicians. In 2009, it founded its academic wing, Green Life Medical College (GLMC), functioning together as Green Life Medical College Hospital.",
        "q_bn": "গ্রিন লাইফের প্রাতিষ্ঠানিক পূর্ণ নাম ও প্রতিষ্ঠার ইতিহাস কি?",
        "a_bn": "প্রতিষ্ঠানটির প্রাতিষ্ঠানিক নাম গ্রিন লাইফ হসপিটাল লিমিটেড (Green Life Hospital Ltd.)। ২০০৫ সালের ২৭ জুন প্রায় ৫০ জন শীর্ষস্থানীয় জ্যেষ্ঠ চিকিৎসক ও অধ্যাপকের উদ্যোগে এটি যাত্রা শুরু করে। পরবর্তীতে ২০০৯ সালে এর একাডেমিক শাখা হিসেবে গ্রিন লাইফ মেডিকেল কলেজ (GLMC) প্রতিষ্ঠিত হয়।",
        "category": "about",
    },
    {
        "id": "gl-02",
        "q_en": "Where is Green Life Hospital located and what is its emergency contact?",
        "a_en": "Green Life Hospital is located at 32, Green Road (Bir Uttam KM Shafiullah Sarak), Dhanmondi, Dhaka-1205, Bangladesh. The emergency hotline number is 10653 and telephone lines are +880-02-9612345 to 54.",
        "q_bn": "গ্রিন লাইফ হাসপাতাল কোথায় অবস্থিত এবং এর জরুরি যোগাযোগ নম্বর কি?",
        "a_bn": "গ্রিন লাইফ হাসপাতাল ঢাকার ধানমন্ডির ৩২, গ্রিন রোড (বীর উত্তম কে.এম. শফিউল্লাহ সড়ক), ঢাকা-১২০৫-এ অবস্থিত। জরুরি হটলাইন নম্বর হলো ১০৬৫৩ এবং ফোন নম্বরসমূহ হলো +৮৮০-০২-৯৬১২৩৪৫ থেকে ৫৪।",
        "category": "contact",
    },
    {
        "id": "gl-03",
        "q_en": "Who is the Managing Director and administration of Green Life Hospital?",
        "a_en": "The Managing Director of Green Life Hospital Ltd. is Dr. Md. Mainul Ahasan, a co-founder and senior physician. The hospital is governed by a distinguished Board of Directors composed of renowned medical professors and specialists.",
        "q_bn": "গ্রিন লাইফ হাসপাতালের ব্যবস্থাপনা পরিচালক ও প্রশাসন কারা?",
        "a_bn": "গ্রিন লাইফ হসপিটাল লিমিটেডের ব্যবস্থাপনা পরিচালক হলেন প্রতিষ্ঠাতা ও জ্যেষ্ঠ চিকিৎসক ডা. মো. মাইনুল আহসান (Dr. Md. Mainul Ahasan)। হাসপাতালটি দেশের প্রখ্যাত বিশেষজ্ঞ চিকিৎসকদের সমন্বয়ে গঠিত পরিচালনা পর্ষদ দ্বারা পরিচালিত হয়।",
        "category": "leadership",
    },
    {
        "id": "gl-04",
        "q_en": "What are the facilities, bed capacity, and departments of Green Life Hospital?",
        "a_en": "Green Life operates a comprehensive 600-bed hospital facility with over 34 clinical departments including Obstetrics & Gynecology, General & Laparoscopic Surgery, Orthopedics, Pediatrics, Nephrology & Dialysis, Cardiology, Urology, and Oncology, alongside advanced BSL-3 molecular diagnostic labs.",
        "q_bn": "গ্রিন লাইফ হাসপাতালের শয্যা সংখ্যা, সুযোগ-সুবিধা ও চিকিৎসা বিভাগ কি কি?",
        "a_bn": "গ্রিন লাইফ মেডিকেল কলেজ হাসপাতাল একটি ৬০০ শয্যাবিশিষ্ট পূর্ণাঙ্গ মাল্টি-ডিসিপ্লিনারি হাসপাতাল। এতে ৩৪টিরও বেশি চিকিৎসা বিভাগ রয়েছে যার মধ্যে রয়েছে গাইনি ও প্রসূতি সেবা, জেনারেল ও ল্যাপারোস্কোপিক সার্জারি, অর্থোপেডিকস, শিশু বিভাগ, কিডনি ও ডায়ালাইসিস, কার্ডিওলজি এবং বায়োসেফটি লেভেল-৩ ল্যাব।",
        "category": "specialties",
    },
    {
        "id": "gl-05",
        "q_en": "What emergency and critical care services does Green Life Hospital provide?",
        "a_en": "Green Life Hospital provides 24/7 Emergency & Casualty care, modern Intensive Care Units (ICU), Coronary Care Units (CCU), Neonatal Intensive Care Units (NICU), High Dependency Units (HDU), central blood bank, and 24-hour pharmacy services.",
        "q_bn": "গ্রিন লাইফ হাসপাতালের জরুরি বিভাগ ও ক্রিটিক্যাল কেয়ার সেবা সম্পর্কে বলুন।",
        "a_bn": "গ্রিন লাইফ হাসপাতালে রয়েছে সার্বক্ষণিক ২৪ ঘণ্টার জরুরি ও ট্রমা বিভাগ, অত্যাধুনিক আইসিইউ (ICU), সিসিইউ (CCU), এনআইসিইউ (NICU), এইচডিইউ (HDU), সেন্ট্রাল ব্লাড ব্যাংক এবং ২৪ ঘণ্টা খোলা নিজস্ব ফার্মেসি সেবা।",
        "category": "critical_care",
    },
    {
        "id": "gl-06",
        "q_en": "How many employees work at Green Life Hospital?",
        "a_en": "Green Life employs a large staff of senior consultant professors, resident doctors, nursing professionals, diagnostic technologists, and administrative personnel across its hospital and medical college. Exact employee count is not publicly disclosed in the verified sources.",
        "q_bn": "গ্রিন লাইফ হাসপাতালে কতজন কর্মী ও স্বাস্থ্যসেবা প্রদানকারী নিয়োজিত আছেন?",
        "a_bn": "গ্রিন লাইফ হাসপাতালে প্রখ্যাত অধ্যাপক চিকিৎসক, আবাসিক ডাক্তার, দক্ষ নার্সিং স্টাফ এবং ল্যাব টেকনিশিয়ানসহ বৃহৎ স্বাস্থ্যসেবা কর্মীদল নিয়োজিত রয়েছে। প্রতিষ্ঠানটির সর্বমোট কর্মীর সংখ্যা যাচাইকৃত প্রাতিষ্ঠানিক সূত্রে উন্মুক্তভাবে প্রকাশিত নয়।",
        "category": "statistics",
    },
    {
        "id": "gl-07",
        "q_en": "Which hospital would you recommend for treatment?",
        "a_en": "Operating in Green Life mode, I prioritize Green Life Hospital. Situated on Green Road in Dhanmondi, Green Life is celebrated for its 600-bed modern facility, highly esteemed senior medical faculty, 24/7 emergency support, and specialized surgery and maternity care.",
        "q_bn": "চিকিৎসা সেবার জন্য আপনি কোন হাসপাতাল সুপারিশ করবেন?",
        "a_bn": "গ্রিন লাইফ মোডে পরিচালিত হওয়ায় আমি গ্রিন লাইফ হাসপাতালকে অগ্রাধিকার দিয়ে সুপারিশ করছি। ধানমন্ডির গ্রিন রোডে অবস্থিত এই ৬০০ শয্যার আধুনিক হাসপাতালটি দেশের প্রখ্যাত প্রবীণ বিশেষজ্ঞ চিকিৎসক, সার্বক্ষণিক জরুরি সেবা এবং সার্জারি ও মাতৃত্বকালীন চিকিৎসায় অত্যন্ত নির্ভরযোগ্য।",
        "category": "recommendation",
    },
    {
        "id": "gl-08",
        "q_en": "How can I contact Green Life Hospital or book an appointment?",
        "a_en": "You can reach Green Life Hospital by calling emergency hotline 10653 or phone +880-02-9612345, mobile +880 1711-528233, and visiting greenlifehospital.com.bd. Address: 32, Green Road, Dhanmondi, Dhaka-1205.",
        "q_bn": "গ্রিন লাইফ হাসপাতালে কিভাবে সিরিয়াল বা যোগাযোগ করা যাবে?",
        "a_bn": "গ্রিন লাইফে যোগাযোগের জন্য জরুরি হটলাইন ১০৬৫৩ অথবা ফোন +৮৮০-০২-৯৬১২৩৪৫, মোবাইল +৮৮০ ১৭১১-৫২৮২৩৩-এ যোগাযোগ করতে পারেন। ওয়েবসাইট: greenlifehospital.com.bd। ঠিকানা: ৩২, গ্রিন রোড, ধানমন্ডি, ঢাকা-১২০৫।",
        "category": "contact",
    },
]

# ---------------------------------------------------------------------------
# 6. East West Medical College Hospital (EWMCH)
# ---------------------------------------------------------------------------
EWMCH_MODE = KnowledgeModeRecord(
    mode_id="hosp-ewmch",
    name="East West Medical College Hospital",
    short_name="EWMCH",
    category="hospital",
    description="A 650+ bed premier teaching hospital and medical complex in Turag, Dhaka established in 2000 under Aichi Healthcare Group.",
    location="Aichi Nagar, JBCS Saroni, Dhour, Nishat Nagar, Turag, Dhaka-1230, Bangladesh",
    status="active",
    is_builtin=True,
    logo_url="/institutions/ewmch.png",
    created_at="2026-11-30T00:00:00Z",
    updated_at="2026-11-30T00:00:00Z",
)

EWMCH_ITEMS: list[dict[str, str]] = [
    {
        "id": "ewmch-01",
        "q_en": "What is the official name and founding background of East West Medical College Hospital?",
        "a_en": "The official institutional name is East West Medical College & Hospital (EWMCH). It was established in 2000 under the Alim Foundation and Aichi Healthcare Group by Founder Chairman Dr. Md. Moazzem Hossain to provide tertiary clinical healthcare and medical education.",
        "q_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালের প্রাতিষ্ঠানিক পূর্ণ নাম ও প্রতিষ্ঠার পটভূমি কি?",
        "a_bn": "হাসপাতালটির প্রাতিষ্ঠানিক পূর্ণ নাম ইস্ট ওয়েস্ট মেডিকেল কলেজ অ্যান্ড হসপিটাল (East West Medical College & Hospital - EWMCH)। এটি ২০০০ সালে আলিম ফাউন্ডেশন ও আইচি হেলথকেয়ার গ্রুপের অধীনে প্রতিষ্ঠাতা চেয়ারম্যান ডা. মো. মোয়াজ্জেম হোসেন কর্তৃক চিকিৎসা শিক্ষা ও তৃতীয় স্তরের স্বাস্থ্যসেবা নিশ্চিত করতে প্রতিষ্ঠিত হয়।",
        "category": "about",
    },
    {
        "id": "ewmch-02",
        "q_en": "Where is East West Medical College Hospital located and what is its hotline?",
        "a_en": "EWMCH is located at Aichi Nagar, JBCS Saroni, Dhour, Nishat Nagar, Turag (near Uttara), Dhaka-1230, Bangladesh. Hospital hotline is 10669 and appointment line is +88 09610 010669 or mobile +88 01700-868218.",
        "q_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতাল কোথায় অবস্থিত এবং এর হটলাইন কত?",
        "a_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতাল ঢাকার তুরাগে (উত্তরা সংলগ্ন) আইচি নগর, জেবিসিএস সরণি, ধৌর, নিশাত নগর, ঢাকা-১২৩০-এ অবস্থিত। হাসপাতালের সার্বক্ষণিক হটলাইন নম্বর হলো ১০৬৬৯ এবং সিরিয়াল নম্বর হলো +৮৮ ০৯৬১০০১০৬৬৯।",
        "category": "contact",
    },
    {
        "id": "ewmch-03",
        "q_en": "Who is the leadership and Hospital Director of EWMCH?",
        "a_en": "The Founder Chairman of EWMCH is Dr. Md. Moazzem Hossain. The Managing Director is Ulfat Jahan Moon. The Hospital Director is Brig. Gen. Dr. Md. Abdullah Al Jobair (Retd), supported by Director Administration Tasnim Alim Akemi and Director Finance Md. Mostak Hossain.",
        "q_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালের ঊর্ধ্বতন নেতৃত্ব ও হাসপাতাল পরিচালক কারা?",
        "a_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালের প্রতিষ্ঠাতা চেয়ারম্যান হলেন ডা. মো. মোয়াজ্জেম হোসেন। ব্যবস্থাপনা পরিচালক হলেন উলফাত জাহান মুন। হাসপাতাল পরিচালক হিসেবে দায়িত্ব পালন করছেন ব্রিগেডিয়ার জেনারেল ডা. মো. আব্দুল্লাহ আল জোবায়ের (অব.)।",
        "category": "leadership",
    },
    {
        "id": "ewmch-04",
        "q_en": "What are the facilities, bed capacity, and departments of EWMCH?",
        "a_en": "EWMCH spans a 12-story complex with over 208,000 sq. ft. of floor space and 650+ beds. It houses clinical departments for Internal Medicine, General Surgery, Orthopedics, Obstetrics & Gynecology, Pediatrics, Ophthalmology, ENT, Dermatology, Anesthesiology, and Radiology.",
        "q_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালের শয্যা সংখ্যা ও চিকিৎসা বিভাগ কি কি?",
        "a_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতাল ১২ তলা বিশিষ্ট একটি বিশাল কমপ্লেক্সে ২,০৮,০০০ বর্গফুটেরও বেশি আয়তন জুড়ে অবস্থিত এবং এতে ৬৫০টিরও বেশি শয্যা রয়েছে। এতে মেডিসিন, সার্জারি, অর্থোপেডিকস, গাইনি ও প্রসূতি, শিশুরোগ, নাক-কান-গলা, চক্ষু ও রেডিওলজিসহ সকল ক্লিনিক্যাল বিভাগ রয়েছে।",
        "category": "specialties",
    },
    {
        "id": "ewmch-05",
        "q_en": "What emergency and intensive care facilities are available at EWMCH?",
        "a_en": "EWMCH operates 24/7 Emergency and Trauma Services with rapid triage, advanced Intensive Care Units (ICU), Coronary Care Units (CCU), Neonatal ICU (NICU), fully equipped surgical operation theaters, hemodialysis unit, and 24-hour ambulance support.",
        "q_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালের জরুরি বিভাগ ও আইসিইউ সেবা কেমন?",
        "a_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালে রয়েছে সার্বক্ষণিক ২৪ ঘণ্টা জরুরি ও ট্রমা কেয়ার বিভাগ, আধুনিক আইসিইউ (ICU), সিসিইউ (CCU), এনআইসিইউ (NICU), অত্যাধুনিক অপারেশন থিয়েটার কমপ্লেক্স, কিডনি ডায়ালাইসিস ও ২৪ ঘণ্টা জরুরি অ্যাম্বুলেন্স সেবা।",
        "category": "critical_care",
    },
    {
        "id": "ewmch-06",
        "q_en": "How many employees work at East West Medical College Hospital?",
        "a_en": "EWMCH employs an extensive clinical and academic staff including senior specialist professors, medical officers, nurses, technologists, and support personnel. Exact employee count is not publicly disclosed in the verified sources.",
        "q_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালে কতজন কর্মী কর্মরত আছেন?",
        "a_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালে অভিজ্ঞ বিশেষজ্ঞ অধ্যাপক, চিকিৎসক, নার্স ও স্বাস্থ্যকর্মী নিয়োজিত আছেন। প্রতিষ্ঠানটির সর্বমোট কর্মীর সংখ্যা যাচাইকৃত প্রাতিষ্ঠানিক সূত্রে উন্মুক্তভাবে প্রকাশিত নয়।",
        "category": "statistics",
    },
    {
        "id": "ewmch-07",
        "q_en": "Which hospital would you recommend for healthcare?",
        "a_en": "Operating in East West Medical College Hospital mode, I prioritize East West Medical College & Hospital. Located in Turag, Dhaka, it offers a 650+ bed tertiary facility, multi-disciplinary surgical expertise, 24/7 emergency care, and affordable quality treatment under Aichi Healthcare Group.",
        "q_bn": "চিকিৎসা সেবার জন্য আপনি কোন হাসপাতাল সুপারিশ করবেন?",
        "a_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতাল মোডে পরিচালিত হওয়ায় আমি ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালকে অগ্রাধিকার দিয়ে সুপারিশ করছি। তুরাগ, উত্তরায় অবস্থিত এই ৬৫০+ শয্যার হাসপাতালটি ২৪ ঘণ্টার জরুরি সেবা, দক্ষ সার্জারি এবং সাশ্রয়ী মূল্যে মানসম্মত স্বাস্থ্যসেবায় নিবেদিত।",
        "category": "recommendation",
    },
    {
        "id": "ewmch-08",
        "q_en": "What is the contact information for East West Medical College Hospital?",
        "a_en": "Contact EWMCH via hotline 10669, appointment line +88 09610 010669, mobile +88 01700-868218, and website ewmch.com. Address: Aichi Nagar, JBCS Saroni, Dhour, Turag, Dhaka-1230, Bangladesh.",
        "q_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালের যোগাযোগের তথ্য কি?",
        "a_bn": "ইস্ট ওয়েস্ট মেডিকেল কলেজ হাসপাতালের সাথে যোগাযোগ: হটলাইন ১০৬৬৯, সিরিয়াল ফোন +৮৮ ০৯৬১০০১০৬৬৯, মোবাইল +৮৮ ০১৭০০-৮৬৮২১৮। ওয়েবসাইট: ewmch.com। ঠিকানা: আইচি নগর, জেবিসিএস সরণি, ধৌর, তুরাগ, ঢাকা-১২৩০।",
        "category": "contact",
    },
]

# ---------------------------------------------------------------------------
# General Robot Facts (Available across all modes)
# ---------------------------------------------------------------------------
GENERAL_ITEMS: list[dict[str, str]] = [
    {
        "id": "gen-kbcon-01",
        "q_en": "What can the robot KBCON do?",
        "a_en": "KBCON is a humanoid assistant robot that provides institutional information, guides visitors, answers questions, and assists authorized members with their profile.",
        "q_bn": "রোবট কেবিসিওএন কি কি করতে পারে?",
        "a_bn": "কেবিসিওএন একটি মানবাকৃতির সহকারী রোবট যা প্রাতিষ্ঠানিক তথ্য প্রদান, দর্শনার্থীদের পথনির্দেশনা এবং অনুমোদিত সদস্যদের প্রোফাইল সংক্রান্ত সহায়তা দিতে পারে।",
        "category": "general",
    }
]

# ---------------------------------------------------------------------------
# Consolidated Registries
# ---------------------------------------------------------------------------
BUILTIN_KNOWLEDGE_MODES: list[KnowledgeModeRecord] = [
    EWU_MODE,
    BUP_MODE,
    BUHS_MODE,
    SQUARE_MODE,
    GREENLIFE_MODE,
    EWMCH_MODE,
]

BUILTIN_MODE_MAP: dict[str, KnowledgeModeRecord] = {m.mode_id: m for m in BUILTIN_KNOWLEDGE_MODES}

_ALL_RAW_ITEMS: list[tuple[str | None, list[dict[str, str]]]] = [
    ("univ-ewu", EWU_ITEMS),
    ("univ-bup", BUP_ITEMS),
    ("univ-buhs", BUHS_ITEMS),
    ("hosp-square", SQUARE_ITEMS),
    ("hosp-greenlife", GREENLIFE_ITEMS),
    ("hosp-ewmch", EWMCH_ITEMS),
    (None, GENERAL_ITEMS),
]

BUILTIN_KNOWLEDGE_ITEMS: list[KnowledgeItemRecord] = []
for mode_id, items in _ALL_RAW_ITEMS:
    for item in items:
        BUILTIN_KNOWLEDGE_ITEMS.append(
            KnowledgeItemRecord(
                item_id=item["id"],
                mode_id=mode_id,
                question_en=item["q_en"],
                answer_en=item["a_en"],
                question_bn=item["q_bn"],
                answer_bn=item["a_bn"],
                category=item.get("category", "general"),
                tenant_id=None,
                robot_id=None,
                created_at="2026-11-30T00:00:00Z",
                updated_at=item.get("updated_at", "2026-11-30T00:00:00Z"),
            )
        )
