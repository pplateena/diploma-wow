# Список використаних джерел — source material

Compiled 2026-10-05. Every field of every entry was checked against a fetched authoritative record (Crossref, arXiv, the official proceedings sites, the OpenReview API, library catalogues). The record checked is named under each entry. Formatting: ДСТУ 8302:2015, as in `practice/04_звіт_v2.md`. Reading the works themselves is still owed: verifying a citation is not the same as verifying what the thesis says a work contains.

**Ready-to-paste list is at the end.** Thesis numbering follows its alphabetical order; renumber when an entry is added or dropped.

Method: every field below was read from a page or API response fetched on 05.10.2026
(Crossref REST API, arXiv API/abs pages, proceedings.neurips.cc metadata and BibTeX,
proceedings.mlr.press, roboticsproceedings.org BibTeX, jmlr.org/tmlr BibTeX, OpenReview v1
search API, ala-workshop.github.io + camera-ready PDF, GitHub raw files, Stanford SearchWorks,
OpenLibrary, Beebe's Dr. Dobb's bibliography at ftp.math.utah.edu). Nothing was filled from memory.
DBLP could not be used (bot-verification wall / HTTP 429), nor could link.springer.com,
mitpress.mit.edu or openreview.net/forum pages (403 / challenge pages).

Existing formatted entries compared against: `docs/academic/practice/04_звіт_v2.md` lines 498–507.

---

## Group A — existing entries

### A1 — VERIFIED
Source: https://api.crossref.org/works/10.1109/CoG51982.2022.9893617
Authors Pearce Tim, Zhu Jun; title, container "2022 IEEE Conference on Games (CoG)", pages 104-111, 2022 all match.

Pearce T., Zhu J. Counter-Strike Deathmatch with Large-Scale Behavioural Cloning. 2022 IEEE Conference on Games (CoG). 2022. P. 104–111. DOI: 10.1109/CoG51982.2022.9893617.

### A2 — VERIFIED
Sources: https://www.roboticsproceedings.org/rss19/p016.html (BibTeX: Tony Z. Zhao, Vikash Kumar, Sergey Levine, Chelsea Finn; Proceedings of Robotics: Science and Systems; 2023; Daegu, Republic of Korea; DOI 10.15607/RSS.2023.XIX.016); Crossref 10.15607/rss.2023.xix.016 (container "Robotics: Science and Systems XIX"). RSS papers carry no page numbers — none to add.

Zhao T. Z., Kumar V., Levine S., Finn C. Learning Fine-Grained Bimanual Manipulation with Low-Cost Hardware. Robotics: Science and Systems XIX. Daegu, 2023. DOI: 10.15607/RSS.2023.XIX.016.

### A3 — VERIFIED (optional: add URL and place)
Sources: https://proceedings.mlr.press/v15/ (entry "Stephane Ross, Geoffrey Gordon, Drew Bagnell; Proceedings of the Fourteenth International Conference on Artificial Intelligence and Statistics, PMLR 15:627-635"; volume held in Fort Lauderdale, FL, USA, 11–13 April 2011); https://arxiv.org/abs/1011.0686 (authors "Stephane Ross, Geoffrey J. Gordon, J. Andrew Bagnell"; "Appearing in ... AISTATS 2011").
Note: PMLR spells the third author "Drew Bagnell"; arXiv "J. Andrew Bagnell". "Bagnell J. A." is supported by arXiv. No DOI exists.

Ross S., Gordon G., Bagnell J. A. A Reduction of Imitation Learning and Structured Prediction to No-Regret Online Learning. Proceedings of the Fourteenth International Conference on Artificial Intelligence and Statistics (AISTATS 2011). Fort Lauderdale, 2011. PMLR. Vol. 15. P. 627–635. URL: https://proceedings.mlr.press/v15/ross11a.html (дата звернення: 05.10.2026).

### A4 — VERIFIED (access date refreshed 02.10 → 05.10.2026)
Source: https://jmlr.org/tmlr/papers/bib/a68SUt6zFt.bib (journal "Transactions on Machine Learning Research", year 2024, ISSN 2835-8856, url openreview forum a68SUt6zFt, 26 authors, first three Maxime Oquab, Timothée Darcet, Théo Moutakanni; listing on https://jmlr.org/tmlr/papers/ dated January 2024, "Featured Certification").

Oquab M., Darcet T., Moutakanni T. et al. DINOv2: Learning Robust Visual Features without Supervision. Transactions on Machine Learning Research. 2024. URL: https://openreview.net/forum?id=a68SUt6zFt (дата звернення: 05.10.2026).

### A5 — VERIFIED
Source: https://api.crossref.org/works/10.1109/cvpr.2016.91 (Redmon Joseph, Divvala Santosh, Girshick Ross, Farhadi Ali; CVPR 2016; pages 779-788).

Redmon J., Divvala S., Girshick R., Farhadi A. You Only Look Once: Unified, Real-Time Object Detection. 2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR). 2016. P. 779–788. DOI: 10.1109/CVPR.2016.91.

### A6 — VERIFIED (optional: add camera-ready URL)
Sources: https://arxiv.org/abs/2312.02312 (v3; 10 authors, first three Lukas Schäfer, Logan Jones, Anssi Kanervisto; comment "Camera-ready paper presented at the Adaptive and Learning Agents Workshop at the AAMAS 2025 conference"); https://ala-workshop.github.io/ (ALA 2025, 19–20 May 2025, Detroit, Michigan, USA; accepted paper #14, same 10 authors, PDF papers/ALA2025_paper_14.pdf); the camera-ready PDF's own title is "Visual Encoders for Data-Efficient Imitation Learning in Modern Video Games".
Notes: the ALA programme lists a shortened title ("Visual Encoders for Imitation Learning in Modern Video Games"), but the camera-ready PDF and arXiv both carry the full title, so keep the full one. ALA is a workshop with no DOI and no paginated proceedings found. No other (archival) publication was found.

Schäfer L., Jones L., Kanervisto A. et al. Visual Encoders for Data-Efficient Imitation Learning in Modern Video Games. Adaptive and Learning Agents Workshop at AAMAS 2025. Detroit, 2025. arXiv:2312.02312. URL: https://ala-workshop.github.io/papers/ALA2025_paper_14.pdf (дата звернення: 05.10.2026).

### A7 — CORRECTED: DOI added (10.52202/068431-1789)
Sources: https://proceedings.neurips.cc/paper_files/paper/2022/hash/9c7008aff45b5d8f0973b23e1a22ada0-Abstract-Conference.html (citation meta: 9 authors, journal "Advances in Neural Information Processing Systems", volume 35, firstpage 24639, lastpage 24654, doi 10.52202/068431-1789); Crossref 10.52202/068431-1789 (container "Advances in Neural Information Processing Systems 35", pages 24639-24654); https://arxiv.org/abs/2206.11795.
Note: the NeurIPS and Crossref records spell the third author "Zhokov"; the author's own arXiv submission spells "Zhokhov". Kept "Zhokhov" (author's own spelling); either spelling is supported by a fetched record.

Baker B., Akkaya I., Zhokhov P. et al. Video PreTraining (VPT): Learning to Act by Watching Unlabeled Online Videos. Advances in Neural Information Processing Systems 35 (NeurIPS 2022). 2022. P. 24639–24654. DOI: 10.52202/068431-1789.

### A8 — VERIFIED
Source: https://api.crossref.org/works/10.1038/s41586-023-06419-4 (6 authors: Kaufmann, Bauersfeld, Loquercio, Müller, Koltun, Scaramuzza; Nature 620(7976) 982-987; 2023).

Kaufmann E., Bauersfeld L., Loquercio A. et al. Champion-level drone racing using deep reinforcement learning. Nature. 2023. Vol. 620, № 7976. P. 982–987. DOI: 10.1038/s41586-023-06419-4.

### A9 — VERIFIED
Source: https://api.crossref.org/works/10.1109/tro.2024.3400838 (9 authors: Hanover, Loquercio, Bauersfeld, Romero, Penicka, Song, Cioffi, Kaufmann, Scaramuzza; IEEE Transactions on Robotics vol. 40, pages 3044-3067, 2024; no issue number in the record).

Hanover D., Loquercio A., Bauersfeld L. et al. Autonomous Drone Racing: A Survey. IEEE Transactions on Robotics. 2024. Vol. 40. P. 3044–3067. DOI: 10.1109/TRO.2024.3400838.

### A10 — VERIFIED (access date refreshed) — with a note on versions
Sources: https://raw.githubusercontent.com/ultralytics/ultralytics/main/docs/en/models/yolo11.md (section "Citations and Acknowledgments": `@software{yolo11_ultralytics, author = {Glenn Jocher and Jing Qiu}, title = {Ultralytics YOLO11}, version = {11.0.0}, year = {2024}, url = {https://github.com/ultralytics/ultralytics}, license = {AGPL-3.0}}`; "Ultralytics has not published a formal research paper for YOLO11"; DOI pending); https://raw.githubusercontent.com/ultralytics/ultralytics/main/CITATION.cff.
Notes:
- The repo-root CITATION.cff is NOT YOLO11-specific: it describes software "Ultralytics YOLO", authors Jocher G., Qiu J., Chaurasia A., version 8.0.0, released 2023-01-10, and its `preferred-citation` is now an article "Ultralytics YOLO26: Unified Real-Time End-to-End Vision Models" (Jocher, Qiu, Liu, Lyu, Akyon, Kalfaoglu; 2026; DOI 10.48550/arXiv.2606.03748). The YOLO11 model page's own citation is the form the existing entry follows, so it is the right one for a YOLO11 model.
- "Версія 11.0.0" is the version field of that model citation, not a package version. The `ultralytics` package installed in the project's `.venv` is 8.4.126 (from `site-packages/ultralytics-8.4.126.dist-info`). If the text means "the software we ran", the package version is the accurate one; if it means "the YOLO11 model family", 11.0.0 per the docs is fine.

Jocher G., Qiu J. Ultralytics YOLO11 : програмне забезпечення. Версія 11.0.0. 2024. URL: https://github.com/ultralytics/ultralytics (дата звернення: 05.10.2026).

---

## Group B — candidates to add

### B1 — VERIFIED
Source: https://api.crossref.org/works/10.1109/cvpr.2016.90 (He Kaiming, Zhang Xiangyu, Ren Shaoqing, Sun Jian; CVPR 2016; 770-778).

He K., Zhang X., Ren S., Sun J. Deep Residual Learning for Image Recognition. 2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR). 2016. P. 770–778. DOI: 10.1109/CVPR.2016.90.

### B2 — VERIFIED
Source: https://api.crossref.org/works/10.1109/cvpr.2009.5206848 (6 authors: Deng Jia, Dong Wei, Socher Richard, Li Li-Jia, Kai Li, Li Fei-Fei; container "2009 IEEE Conference on Computer Vision and Pattern Recognition"; 248-255; June 2009).

Deng J., Dong W., Socher R. et al. ImageNet: A large-scale hierarchical image database. 2009 IEEE Conference on Computer Vision and Pattern Recognition. 2009. P. 248–255. DOI: 10.1109/CVPR.2009.5206848.

### B3 — VERIFIED
Sources: https://proceedings.neurips.cc/paper_files/paper/1988/hash/812b4ba287f5ee0bc9d43bbf5bbe87fb-Abstract.html ("Advances in Neural Information Processing Systems 1 (NIPS 1988)"); its BibTeX (author Pomerleau, Dean A.; editor D. Touretzky; publisher Morgan-Kaufmann; volume 1; year 1988; pages field empty); pages 305–313 read from the page headers of the official PDF (first page "305", last "313"). No DOI.

Pomerleau D. A. ALVINN: An Autonomous Land Vehicle in a Neural Network. Advances in Neural Information Processing Systems 1 (NIPS 1988) / ed. by D. Touretzky. Morgan Kaufmann, 1988. P. 305–313. URL: https://proceedings.neurips.cc/paper_files/paper/1988/hash/812b4ba287f5ee0bc9d43bbf5bbe87fb-Abstract.html (дата звернення: 05.10.2026).

### B4 — VERIFIED
Source: arXiv API, id 1604.07316 (13 authors, first three Mariusz Bojarski, Davide Del Testa, Daniel Dworakowski; submitted 2016-04-25; no journal ref).

Bojarski M., Del Testa D., Dworakowski D. et al. End to End Learning for Self-Driving Cars. arXiv preprint. 2016. arXiv:1604.07316. URL: https://arxiv.org/abs/1604.07316 (дата звернення: 05.10.2026).

### B5 — VERIFIED
Sources: https://api.crossref.org/works/10.1109/icra.2018.8460487 (5 authors: Codevilla, Muller, Lopez, Koltun, Dosovitskiy; ICRA 2018; 4693-4700); arXiv 1710.02410 for diacritics (Matthias Müller, Antonio López). Crossref title capitalisation is "End-to-End Driving Via Conditional Imitation Learning".

Codevilla F., Müller M., López A. et al. End-to-End Driving Via Conditional Imitation Learning. 2018 IEEE International Conference on Robotics and Automation (ICRA). 2018. P. 4693–4700. DOI: 10.1109/ICRA.2018.8460487.

### B6 — VERIFIED
Sources: https://api.crossref.org/works/10.1109/iccv.2019.00942 (Codevilla, Santana, Lopez, Gaidon; ICCV 2019; 9328-9337); arXiv 1904.08980 ("Antonio M. López").

Codevilla F., Santana E., López A. M., Gaidon A. Exploring the Limitations of Behavior Cloning for Autonomous Driving. 2019 IEEE/CVF International Conference on Computer Vision (ICCV). 2019. P. 9328–9337. DOI: 10.1109/ICCV.2019.00942.

### B7 — VERIFIED (no pagination published)
Sources: https://proceedings.neurips.cc/paper_files/paper/2019/hash/947018640bf36a2bb609d3557a285329-Abstract.html and its BibTeX (de Haan Pim, Jayaraman Dinesh, Levine Sergey; Advances in Neural Information Processing Systems, vol. 32, 2019; publisher Curran Associates; pages field empty; no DOI). Page numbers are not given by the official proceedings, so the entry uses the URL.

de Haan P., Jayaraman D., Levine S. Causal Confusion in Imitation Learning. Advances in Neural Information Processing Systems 32 (NeurIPS 2019). 2019. URL: https://proceedings.neurips.cc/paper_files/paper/2019/hash/947018640bf36a2bb609d3557a285329-Abstract.html (дата звернення: 05.10.2026).

### B8 — VERIFIED
Source: https://api.crossref.org/works/10.1109/icra.2019.8793698 (Kelly Michael, Sidrane Chelsea, Driggs-Campbell Katherine, Kochenderfer Mykel J.; ICRA 2019; 8077-8083).

Kelly M., Sidrane C., Driggs-Campbell K., Kochenderfer M. J. HG-DAgger: Interactive Imitation Learning with Human Experts. 2019 International Conference on Robotics and Automation (ICRA). 2019. P. 8077–8083. DOI: 10.1109/ICRA.2019.8793698.

### B9 — VERIFIED
Sources: https://www.roboticsproceedings.org/rss19/p026.html (BibTeX: Cheng Chi, Siyuan Feng, Yilun Du, Zhenjia Xu, Eric Cousineau, Benjamin CM Burchfiel, Shuran Song; RSS 2023, Daegu, Republic of Korea; DOI 10.15607/RSS.2023.XIX.026); Crossref 10.15607/rss.2023.xix.026.
Note: an extended journal version exists — Crossref 10.1177/02783649241273668: Chi C., Xu Z., Feng S. et al. The International Journal of Robotics Research, vol. 44, issue 10-11, pages 1684-1704 (online 2024-10-11, print 2025-09). Different author order (8 authors). Cite whichever version the text actually draws on.

Chi C., Feng S., Du Y. et al. Diffusion Policy: Visuomotor Policy Learning via Action Diffusion. Robotics: Science and Systems XIX. Daegu, 2023. DOI: 10.15607/RSS.2023.XIX.026.

### B10 — VERIFIED
Source: https://api.crossref.org/works?query.bibliographic=Osa+An+Algorithmic+Perspective... → DOI 10.1561/2300000053 (6 authors: Osa, Pajarinen, Neumann, Bagnell, Abbeel, Peters; "Foundations and Trends® in Robotics", vol. 7, issue 1-2, pages 1-179, 2018-03-27).

Osa T., Pajarinen J., Neumann G. et al. An Algorithmic Perspective on Imitation Learning. Foundations and Trends in Robotics. 2018. Vol. 7, № 1–2. P. 1–179. DOI: 10.1561/2300000053.

### B11 — VERIFIED
Source: https://api.crossref.org/works/10.1145/3054912 (title "Imitation Learning", subtitle "A Survey of Learning Methods"; Hussein Ahmed, Gaber Mohamed Medhat, Elyan Eyad, Jayne Chrisina; ACM Computing Surveys vol. 50, issue 2, pages 1-35; published 2017-04-06 per the record's assertion and "issued" date).
Note: the same Crossref record also carries published-print 2018-03-31. Year 2017 follows "issued"/"published".

Hussein A., Gaber M. M., Elyan E., Jayne C. Imitation Learning: A Survey of Learning Methods. ACM Computing Surveys. 2017. Vol. 50, № 2. P. 1–35. DOI: 10.1145/3054912.

### B12 — VERIFIED
Source: https://api.crossref.org/works/10.1109/lra.2018.2795643 (Loquercio Antonio, Maqueda Ana I., del-Blanco Carlos R., Scaramuzza Davide; IEEE RA-L vol. 3, issue 2, 1088-1095; April 2018).

Loquercio A., Maqueda A. I., del-Blanco C. R., Scaramuzza D. DroNet: Learning to Fly by Driving. IEEE Robotics and Automation Letters. 2018. Vol. 3, № 2. P. 1088–1095. DOI: 10.1109/LRA.2018.2795643.

### B13 — CORRECTED: first author is Loquercio, not Kaufmann; Kaufmann is second
Source: https://api.crossref.org/works/10.1109/tro.2019.2942989 (6 authors: Loquercio Antonio, Kaufmann Elia, Ranftl Rene, Dosovitskiy Alexey, Koltun Vladlen, Scaramuzza Davide; IEEE T-RO vol. 36, issue 1, pages 1-14, February 2020; title capitalises "With").

Loquercio A., Kaufmann E., Ranftl R. et al. Deep Drone Racing: From Simulation to Reality With Domain Randomization. IEEE Transactions on Robotics. 2020. Vol. 36, № 1. P. 1–14. DOI: 10.1109/TRO.2019.2942989.

### B14 — VERIFIED
Source: https://api.crossref.org/works?query.bibliographic=Mnih+Human-level+control... → DOI 10.1038/nature14236 (19 authors, first three Mnih Volodymyr, Kavukcuoglu Koray, Silver David; Nature 518(7540) 529-533; 2015).

Mnih V., Kavukcuoglu K., Silver D. et al. Human-level control through deep reinforcement learning. Nature. 2015. Vol. 518, № 7540. P. 529–533. DOI: 10.1038/nature14236.

### B15 — VERIFIED
Sources: Crossref DOI 10.1109/cog47356.2020.9231600 (Kanervisto Anssi, Pussinen Joonas, Hautamaki Ville; 2020 IEEE Conference on Games (CoG); 558-565; August 2020); arXiv 2004.00981 for the diacritic ("Ville Hautamäki").

Kanervisto A., Pussinen J., Hautamäki V. Benchmarking End-to-End Behavioural Cloning on Video Games. 2020 IEEE Conference on Games (CoG). 2020. P. 558–565. DOI: 10.1109/CoG47356.2020.9231600.

### B16 — VERIFIED
Sources: OpenReview v1 search API (`api.openreview.net/notes/search`) → note YicbFdNTTy, venue "ICLR 2021 Oral", venueid ICLR.cc/2021/Conference, first authors Dosovitskiy, Beyer, Kolesnikov, Weissenborn; arXiv 2010.11929 (12 authors; "ICLR camera-ready version"). No DOI.

Dosovitskiy A., Beyer L., Kolesnikov A. et al. An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale. International Conference on Learning Representations (ICLR 2021). 2021. URL: https://openreview.net/forum?id=YicbFdNTTy (дата звернення: 05.10.2026).

### B17 — VERIFIED
Source: arXiv API, id 1412.6980v9 (Diederik P. Kingma, Jimmy Ba; comment "Published as a conference paper at the 3rd International Conference for Learning Representations, San Diego, 2015"). ICLR 2015 has no formal proceedings/DOI; arXiv is the citable copy.

Kingma D. P., Ba J. Adam: A Method for Stochastic Optimization. 3rd International Conference on Learning Representations (ICLR 2015). San Diego, 2015. URL: https://arxiv.org/abs/1412.6980 (дата звернення: 05.10.2026).

### B18 — VERIFIED (no pagination published)
Sources: https://proceedings.neurips.cc/paper_files/paper/2019/hash/bdbca288fee7f92f2bfa9f7012727740-Abstract.html and its BibTeX (21 authors, first three Paszke Adam, Gross Sam, Massa Francisco; Advances in Neural Information Processing Systems vol. 32, 2019; Curran Associates; pages field empty; no DOI).

Paszke A., Gross S., Massa F. et al. PyTorch: An Imperative Style, High-Performance Deep Learning Library. Advances in Neural Information Processing Systems 32 (NeurIPS 2019). 2019. URL: https://proceedings.neurips.cc/paper_files/paper/2019/hash/bdbca288fee7f92f2bfa9f7012727740-Abstract.html (дата звернення: 05.10.2026).

### B19 — VERIFIED
Source: Crossref DOI 10.18653/v1/2020.emnlp-demos.6 (22 authors, first three Wolf Thomas, Debut Lysandre, Sanh Victor; "Proceedings of the 2020 Conference on Empirical Methods in Natural Language Processing: System Demonstrations"; 38-45; 2020; ACL).

Wolf T., Debut L., Sanh V. et al. Transformers: State-of-the-Art Natural Language Processing. Proceedings of the 2020 Conference on Empirical Methods in Natural Language Processing: System Demonstrations. 2020. P. 38–45. DOI: 10.18653/v1/2020.emnlp-demos.6.

### B20 — VERIFIED
Sources: https://api.crossref.org/works/10.1007/978-3-319-10602-1_48 (8 authors, first three Lin Tsung-Yi, Maire Michael, Belongie Serge; pages 740-755; Springer, Cham, 2014; series LNCS); https://api.crossref.org/works/10.1007/978-3-319-10602-1 (book "Computer Vision – ECCV 2014", subtitle "13th European Conference, Zurich, Switzerland, September 6-12, 2014, Proceedings, Part V", editors Fleet, Pajdla, Schiele, Tuytelaars); LNCS volume number from https://searchworks.stanford.edu/view/11926678 ("Series: Lecture Notes in Computer Science, 0302-9743 ; 8693"; "Cham : Springer, 2014").

Lin T.-Y., Maire M., Belongie S. et al. Microsoft COCO: Common Objects in Context. Computer Vision – ECCV 2014 : 13th European Conference, Zurich, Switzerland, September 6–12, 2014, Proceedings, Part V. Cham : Springer, 2014. P. 740–755. (Lecture Notes in Computer Science ; Vol. 8693). DOI: 10.1007/978-3-319-10602-1_48.

### B21 — CORRECTED: year is 2000 (not 1995/1999); editors and subtitle added
Sources: https://api.crossref.org/works/10.1093/oso/9780198538677.003.0006 (Bain Michael, Sammut Claude; "A framework for behavioural cloning"; container "Machine Intelligence 15"; pages 103-129; Oxford University Press, Oxford; published-print 2000-01-27); https://api.crossref.org/works/10.1093/oso/9780198538677.001.0001 (book; editors Furukawa K., Michie D., Muggleton S.; 2000); https://openlibrary.org/isbn/9780198538677.json ("Machine Intelligence 15", subtitle "Intelligent Agents", editors K. Furukawa, D. Michie, S. Muggleton, published February 28, 2000).
Note: 1999 is a year often seen in citations of this chapter; neither fetched record supports it. (1995 would be the workshop year; not checked.)

Bain M., Sammut C. A Framework for Behavioural Cloning. Machine Intelligence 15: Intelligent Agents / ed. by K. Furukawa, D. Michie, S. Muggleton. Oxford : Oxford University Press, 2000. P. 103–129. DOI: 10.1093/oso/9780198538677.003.0006.

### B22 — VERIFIED (page count from OpenLibrary)
Sources: http://incompleteideas.net/book/the-book-2nd.html (authors' own page: "Richard S. Sutton and Andrew G. Barto", "Second Edition", "MIT Press, Cambridge, MA, 2018"); https://openlibrary.org/isbn/9780262039246.json (title "Reinforcement Learning", subtitle "An Introduction", publisher "A Bradford Book" [MIT Press imprint], Nov 13, 2018, 552 pages). mitpress.mit.edu returned 403, so the page count rests on OpenLibrary only.

Sutton R. S., Barto A. G. Reinforcement Learning: An Introduction. 2nd ed. Cambridge, MA : MIT Press, 2018. 552 p.

### B23 — VERIFIED (pages from a curated bibliography; see note)
Source: https://ftp.math.utah.edu/pub/tex/bib/dr-dobbs-2000.bib, entry Bradski:2000:OL (author Gary Bradski; "The {OpenCV} Library"; Dr. Dobb's Journal; volume 25, number 11, pages "120, 122--125", November 2000; ISSN 1044-789X). The same entry in the PDF version of that bibliography expands the journal as "Dr. Dobb's Journal of Software Tools".
Note: a web-search summary claimed "pages 120-123"; no fetched record supports that, and the Beebe bibliography (indexed from the magazine) gives 120, 122–125. No DOI exists.

Bradski G. The OpenCV Library. Dr. Dobb's Journal of Software Tools. 2000. Vol. 25, № 11. P. 120, 122–125.

---

## Ukrainian-authored peer-reviewed sources (optional)

None was found in the three journals named («Вісник НУ ЛП. Інформаційні системи та мережі», «Штучний інтелект», «Радіоелектроніка, інформатика, управління») that is both on-topic and inside 2020–2025. Crossref searches of the Lviv Polytechnic DOI prefix (10.23939) and the РІУ prefix (10.15588) gave the following. Fetched and confirmed:

### U1 — VERIFIED
Sources: https://api.crossref.org/works/10.23939/csn2024.02.159 (Muzychenko A., Dunets R.; vol. 6, issue 2, pages 158-170, December 2024; publisher Lviv Polytechnic National University; ISSN 2707-2371; original title in Ukrainian: «Вибір та реалізація методів навігації для безпілотних літальних апаратів на сучасних комп’ютерних компонентах»); landing page https://science.lpnu.ua/csn/all-volumes-and-issues/volume-6-number-2-2024/selection-and-implementation-of-navigation-methods-for-unmanned-aerial-vehicles-on-modern-computer-components (authors Adrian Muzychenko, Roman Dunets; journal «Computer Systems and Networks»; pp. 158-170).
Note: the Ukrainian spelling of the authors' names was not found on a fetched page, so the entry is given in its English metadata form. Topic: UAV navigation methods (not visual learning specifically).

Muzychenko A., Dunets R. Selection and Implementation of Navigation Methods for Unmanned Aerial Vehicles on Modern Computer Components. Computer Systems and Networks. 2024. Vol. 6, № 2. P. 158–170. DOI: 10.23939/csn2024.02.159.

### U2 — VERIFIED
Sources: https://api.crossref.org/works/10.23939/acps2021.02.128 (Koval Ihor; «Advances in Cyber-Physical Systems», vol. 6, issue 2, pages 128-133, 2021; Lviv Polytechnic National University; ISSN 2524-0382 / 2707-0069); landing page https://science.lpnu.ua/acps/all-volumes-and-issues/volume-6-number-2-2021/analysis-algorithms-searching-objects-images (Ihor Koval; pp. 128-133). Topic: CNN object detection in images.

Koval I. Analysis of Algorithms for Searching Objects in Images Using Convolutional Neural Network. Advances in Cyber-Physical Systems. 2021. Vol. 6, № 2. P. 128–133. DOI: 10.23939/acps2021.02.128.

### U3 — VERIFIED, but OUTSIDE the requested 2020–2025 range (2026); not in the list below
Source: https://api.crossref.org/works/10.15588/1607-3274-2026-2-8 (Moskalenko V. V., Moskalenko A. S., Moskalenko Y. V., Vatsenko A. V.; «Radio Electronics, Computer Science, Control»; issue 2, pages 85-99, 2026-06-26). This is the closest topical match found (object detection in UAV imagery) and is in one of the named journals.

Moskalenko V. V., Moskalenko A. S., Moskalenko Y. V., Vatsenko A. V. Resource-Efficient, Robust, and Adaptive Object Detection in UAV Imagery. Radio Electronics, Computer Science, Control. 2026. № 2. P. 85–99. DOI: 10.15588/1607-3274-2026-2-8.

---

## Ready-to-paste list (VERIFIED + CORRECTED, alphabetical by first author's Latin surname)

"de Haan" is filed under D (particle kept). Move it to H if the department's convention files by the main surname.

1. Bain M., Sammut C. A Framework for Behavioural Cloning. Machine Intelligence 15: Intelligent Agents / ed. by K. Furukawa, D. Michie, S. Muggleton. Oxford : Oxford University Press, 2000. P. 103–129. DOI: 10.1093/oso/9780198538677.003.0006.
2. Baker B., Akkaya I., Zhokhov P. et al. Video PreTraining (VPT): Learning to Act by Watching Unlabeled Online Videos. Advances in Neural Information Processing Systems 35 (NeurIPS 2022). 2022. P. 24639–24654. DOI: 10.52202/068431-1789.
3. Bojarski M., Del Testa D., Dworakowski D. et al. End to End Learning for Self-Driving Cars. arXiv preprint. 2016. arXiv:1604.07316. URL: https://arxiv.org/abs/1604.07316 (дата звернення: 05.10.2026).
4. Bradski G. The OpenCV Library. Dr. Dobb's Journal of Software Tools. 2000. Vol. 25, № 11. P. 120, 122–125.
5. Chi C., Feng S., Du Y. et al. Diffusion Policy: Visuomotor Policy Learning via Action Diffusion. Robotics: Science and Systems XIX. Daegu, 2023. DOI: 10.15607/RSS.2023.XIX.026.
6. Codevilla F., Müller M., López A. et al. End-to-End Driving Via Conditional Imitation Learning. 2018 IEEE International Conference on Robotics and Automation (ICRA). 2018. P. 4693–4700. DOI: 10.1109/ICRA.2018.8460487.
7. Codevilla F., Santana E., López A. M., Gaidon A. Exploring the Limitations of Behavior Cloning for Autonomous Driving. 2019 IEEE/CVF International Conference on Computer Vision (ICCV). 2019. P. 9328–9337. DOI: 10.1109/ICCV.2019.00942.
8. de Haan P., Jayaraman D., Levine S. Causal Confusion in Imitation Learning. Advances in Neural Information Processing Systems 32 (NeurIPS 2019). 2019. URL: https://proceedings.neurips.cc/paper_files/paper/2019/hash/947018640bf36a2bb609d3557a285329-Abstract.html (дата звернення: 05.10.2026).
9. Deng J., Dong W., Socher R. et al. ImageNet: A large-scale hierarchical image database. 2009 IEEE Conference on Computer Vision and Pattern Recognition. 2009. P. 248–255. DOI: 10.1109/CVPR.2009.5206848.
10. Dosovitskiy A., Beyer L., Kolesnikov A. et al. An Image is Worth 16x16 Words: Transformers for Image Recognition at Scale. International Conference on Learning Representations (ICLR 2021). 2021. URL: https://openreview.net/forum?id=YicbFdNTTy (дата звернення: 05.10.2026).
11. Hanover D., Loquercio A., Bauersfeld L. et al. Autonomous Drone Racing: A Survey. IEEE Transactions on Robotics. 2024. Vol. 40. P. 3044–3067. DOI: 10.1109/TRO.2024.3400838.
12. He K., Zhang X., Ren S., Sun J. Deep Residual Learning for Image Recognition. 2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR). 2016. P. 770–778. DOI: 10.1109/CVPR.2016.90.
13. Hussein A., Gaber M. M., Elyan E., Jayne C. Imitation Learning: A Survey of Learning Methods. ACM Computing Surveys. 2017. Vol. 50, № 2. P. 1–35. DOI: 10.1145/3054912.
14. Jocher G., Qiu J. Ultralytics YOLO11 : програмне забезпечення. Версія 11.0.0. 2024. URL: https://github.com/ultralytics/ultralytics (дата звернення: 05.10.2026).
15. Kanervisto A., Pussinen J., Hautamäki V. Benchmarking End-to-End Behavioural Cloning on Video Games. 2020 IEEE Conference on Games (CoG). 2020. P. 558–565. DOI: 10.1109/CoG47356.2020.9231600.
16. Kaufmann E., Bauersfeld L., Loquercio A. et al. Champion-level drone racing using deep reinforcement learning. Nature. 2023. Vol. 620, № 7976. P. 982–987. DOI: 10.1038/s41586-023-06419-4.
17. Kelly M., Sidrane C., Driggs-Campbell K., Kochenderfer M. J. HG-DAgger: Interactive Imitation Learning with Human Experts. 2019 International Conference on Robotics and Automation (ICRA). 2019. P. 8077–8083. DOI: 10.1109/ICRA.2019.8793698.
18. Kingma D. P., Ba J. Adam: A Method for Stochastic Optimization. 3rd International Conference on Learning Representations (ICLR 2015). San Diego, 2015. URL: https://arxiv.org/abs/1412.6980 (дата звернення: 05.10.2026).
19. Koval I. Analysis of Algorithms for Searching Objects in Images Using Convolutional Neural Network. Advances in Cyber-Physical Systems. 2021. Vol. 6, № 2. P. 128–133. DOI: 10.23939/acps2021.02.128.
20. Lin T.-Y., Maire M., Belongie S. et al. Microsoft COCO: Common Objects in Context. Computer Vision – ECCV 2014 : 13th European Conference, Zurich, Switzerland, September 6–12, 2014, Proceedings, Part V. Cham : Springer, 2014. P. 740–755. (Lecture Notes in Computer Science ; Vol. 8693). DOI: 10.1007/978-3-319-10602-1_48.
21. Loquercio A., Kaufmann E., Ranftl R. et al. Deep Drone Racing: From Simulation to Reality With Domain Randomization. IEEE Transactions on Robotics. 2020. Vol. 36, № 1. P. 1–14. DOI: 10.1109/TRO.2019.2942989.
22. Loquercio A., Maqueda A. I., del-Blanco C. R., Scaramuzza D. DroNet: Learning to Fly by Driving. IEEE Robotics and Automation Letters. 2018. Vol. 3, № 2. P. 1088–1095. DOI: 10.1109/LRA.2018.2795643.
23. Mnih V., Kavukcuoglu K., Silver D. et al. Human-level control through deep reinforcement learning. Nature. 2015. Vol. 518, № 7540. P. 529–533. DOI: 10.1038/nature14236.
24. Muzychenko A., Dunets R. Selection and Implementation of Navigation Methods for Unmanned Aerial Vehicles on Modern Computer Components. Computer Systems and Networks. 2024. Vol. 6, № 2. P. 158–170. DOI: 10.23939/csn2024.02.159.
25. Oquab M., Darcet T., Moutakanni T. et al. DINOv2: Learning Robust Visual Features without Supervision. Transactions on Machine Learning Research. 2024. URL: https://openreview.net/forum?id=a68SUt6zFt (дата звернення: 05.10.2026).
26. Osa T., Pajarinen J., Neumann G. et al. An Algorithmic Perspective on Imitation Learning. Foundations and Trends in Robotics. 2018. Vol. 7, № 1–2. P. 1–179. DOI: 10.1561/2300000053.
27. Paszke A., Gross S., Massa F. et al. PyTorch: An Imperative Style, High-Performance Deep Learning Library. Advances in Neural Information Processing Systems 32 (NeurIPS 2019). 2019. URL: https://proceedings.neurips.cc/paper_files/paper/2019/hash/bdbca288fee7f92f2bfa9f7012727740-Abstract.html (дата звернення: 05.10.2026).
28. Pearce T., Zhu J. Counter-Strike Deathmatch with Large-Scale Behavioural Cloning. 2022 IEEE Conference on Games (CoG). 2022. P. 104–111. DOI: 10.1109/CoG51982.2022.9893617.
29. Pomerleau D. A. ALVINN: An Autonomous Land Vehicle in a Neural Network. Advances in Neural Information Processing Systems 1 (NIPS 1988) / ed. by D. Touretzky. Morgan Kaufmann, 1988. P. 305–313. URL: https://proceedings.neurips.cc/paper_files/paper/1988/hash/812b4ba287f5ee0bc9d43bbf5bbe87fb-Abstract.html (дата звернення: 05.10.2026).
30. Redmon J., Divvala S., Girshick R., Farhadi A. You Only Look Once: Unified, Real-Time Object Detection. 2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR). 2016. P. 779–788. DOI: 10.1109/CVPR.2016.91.
31. Ross S., Gordon G., Bagnell J. A. A Reduction of Imitation Learning and Structured Prediction to No-Regret Online Learning. Proceedings of the Fourteenth International Conference on Artificial Intelligence and Statistics (AISTATS 2011). Fort Lauderdale, 2011. PMLR. Vol. 15. P. 627–635. URL: https://proceedings.mlr.press/v15/ross11a.html (дата звернення: 05.10.2026).
32. Schäfer L., Jones L., Kanervisto A. et al. Visual Encoders for Data-Efficient Imitation Learning in Modern Video Games. Adaptive and Learning Agents Workshop at AAMAS 2025. Detroit, 2025. arXiv:2312.02312. URL: https://ala-workshop.github.io/papers/ALA2025_paper_14.pdf (дата звернення: 05.10.2026).
33. Sutton R. S., Barto A. G. Reinforcement Learning: An Introduction. 2nd ed. Cambridge, MA : MIT Press, 2018. 552 p.
34. Wolf T., Debut L., Sanh V. et al. Transformers: State-of-the-Art Natural Language Processing. Proceedings of the 2020 Conference on Empirical Methods in Natural Language Processing: System Demonstrations. 2020. P. 38–45. DOI: 10.18653/v1/2020.emnlp-demos.6.
35. Zhao T. Z., Kumar V., Levine S., Finn C. Learning Fine-Grained Bimanual Manipulation with Low-Cost Hardware. Robotics: Science and Systems XIX. Daegu, 2023. DOI: 10.15607/RSS.2023.XIX.016.
