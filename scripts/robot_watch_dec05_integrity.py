#!/usr/bin/env python3
"""Scoped Dec 5 ROBOTIS incident repair.

33 independently reconciled article rows from five confirmed delivery state
snapshots. Never rewrite seen/history, destination, schedules, or another
watch. Collapse only verified same-event aliases. Composite articles retain
their own identities; substantive changed facts remain eligible. Future
exact-title/dated RSS matches are conservative and do not override stable
specialized event keys. Source retries are bounded per execution.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import json
import re
import threading
import time
import unicodedata
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

RECORDS = json.loads("[{\"title\":\"삼성SDI, 미국 합작공장서 LFP ESS 솔루션 첫 출하...북미 공급 본격화 - 데일리팝\",\"source\":\"데일리팝\",\"published\":\"2026-12-04T05:35:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiaEFVX3lxTFB6d3JDTmsyZWlLY1lBcTFLSmhJdVY4NDhhOEo1MU9YNXZTMVFseUZ5bm5ENFNyLUwxc0x0QlZYcUFqUG5MQ3ZTMzh5bUVaVVUzS0trVklObE1vTS1BeWpKd1FtZ1dEbXN5?oc=5\",\"group\":\"ess_battery\",\"key\":\"b29a06a35961bd62505682d3583cc65d35004146f828d2707e55561bba395566\",\"family\":\"sdi_first\",\"run_id\":47381406996},{\"title\":\"삼성SDI, 韓美 ESS 배터리 확장 시동…\\\"중장기 성장 기반 강화 지속\\\" - 뉴시스\",\"source\":\"뉴시스\",\"published\":\"2026-12-04T02:32:55+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMieEFVX3lxTE95cXpnLWk0QTVGMlRlMzhlbzlQUXNmWUQ4ZnBXN2NRRWxNcm13TWNMTW9WVnBrdjE2THNPUzVSVUY0Rjlfa3RKU2huSE53NkhRRGJ1ck1CVGVSTmNYeVAzUkQtR3pHdWFpWjI2aWRGWmE2UEZHRGtTWNIBeEFVX3lxTE95cXpnLWk0QTVGMlRlMzhlbzlQUXNmWUQ4ZnBXN2NRRWxNcm13TWNMTW9WVnBrdjE2THNPUzVSVUY0Rjlfa3RKU2huSE53NkhRRGJ1ck1CVGVSTmNYeVAzUkQtR3pHdWFpWjI2aWRGWmE2UEZHRGtTWA?oc=5\",\"group\":\"ess_battery\",\"key\":\"611bedbfa1501cb8b33dab8a7b26b761f01b043e8a3c56ef4ac4a1f24128d488\",\"family\":\"sdi_newsis_combo\",\"run_id\":47381406996},{\"title\":\"한성대, LG전자와 피지컬 AI 핵심기술 개발…로봇 데이터팩토리 연구 참여 - 교수신문\",\"source\":\"교수신문\",\"published\":\"2026-12-04T08:42:36+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiZ0FVX3lxTE52Y3pfbVdvNnpXMFdLcTViQ21vWlhSZmdMU1ItSk1ycG14NFQ1SW1DYXBndnFMLWZucFFTTExoV2JrOUFEUmpHTkZ3SFJzQ1M4VXVHYzJQM2JoNmJ1TU1lYVhkbXBqOXM?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"e3e05b89f45ca576d9239522d5a0263884924fa8e012054d9044c4a3233d6934\",\"family\":\"hanseong\",\"run_id\":47381406996},{\"title\":\"LG전자, CES 2027서 이족 보행 휴머노이드 '클로이드' 첫 공개 - 뉴데일리 경제\",\"source\":\"뉴데일리 경제\",\"published\":\"2026-12-01T01:48:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMie0FVX3lxTFBZdWVtUE5aZEFqek1TbWpQel9kWmVqS1k0OGdjd3RDSXVzSTcyZUtWQ1pXTFFUcEhLNzBmektwSmRGZDlzZHU5YmdGOUtOSExPMGFSWEd6dE5XTkdUb0pFWWQ3dzRFNnhKMzNwOEp3cEZsQWNMa2t5QWF2Z9IBgAFBVV95cUxNTGswakkxd0xfQTNCRXRlcTBJQ2FHSHJibVVuWk10eTFzSEdfWHNmdmxJQ1BJR0RZMDVOWnhmMTE1a2V1a1pic0JFeV85ZzZwMm0ydG1mdXFyaDJ0X3NJT0k3eG8zQUNXcTJGT3JrM29xZ21oTEppMWV6OC14S0lPZw?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"565ded9fba154acb9f535dd2b1d8b77739b8e9ad36f39f44891ef8f0cc3a15e9\",\"family\":\"cloid_invite\",\"run_id\":47381406996},{\"title\":\"LG전자, 이족보행 ‘클로이드’ 첫 공개…내년 CES서 선보인다 - KBS 뉴스\",\"source\":\"KBS 뉴스\",\"published\":\"2026-12-01T01:46:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiW0FVX3lxTE1UVC1WaWNqVG1DWnlXazdwYnhxVTVwbWNiT1YzbnZCZkprdkt0X1BFcE9JRS1OYTBPUjU0RDNDRFkyQ2RUWnpDbXRSWFRKRzNlNUdYRjNjNWVQeDg?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"bf018c201c764573a3456e85a251fe8e000c367be2f5fdecdd91c08012a42e04\",\"family\":\"cloid_invite\",\"run_id\":47381406996},{\"title\":\"휴머노이드 시험대 된 CES 2027…LG전자, ‘이족보행 클로이드’ 첫 공개 - 동아일보\",\"source\":\"동아일보\",\"published\":\"2026-12-01T01:35:34+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMidkFVX3lxTE1nOXlycE1qcWVEcHBZX3dmMElBV2Y2dmNEXzhjZmVsSjBOdjhMY0E1bU5SSXJ0Z3dBV0x2eGZxemxxU1VGTVdKUFpvTXlRVnFEMDFfeGM1V0JDX1l1Y0ZDa2lGTXJZRzlTT2lxSU4tUDJHdXJ3clHSAWZBVV95cUxOZXQtOHgzUmFrRmI0ZTdrUmJVSHB6Zm1YMGNVd1ZhWkRjQlllcEFMNWlZdmViRkZuWUx2TndTYmxSaUl5TXhid2RKaC10SVFEV2VVd2xpU25fS01GaGRSNFFnS1RST1E?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"147e0700f032aad5fc68eb355b912a7f476d0626528c5b99177bfe9bc2c6f04b\",\"family\":\"cloid_invite\",\"run_id\":47381406996},{\"title\":\"LG전자, CES서 ‘두 다리로 선’ 로봇 클로이드 첫 공개 - 경향신문\",\"source\":\"경향신문\",\"published\":\"2026-12-01T01:16:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiWkFVX3lxTE40NGpRcXNqWlp5alBoLUQ3NE01RXBYazlMMWFtaGZqekhYLUhtMGk1emxxb0lqYzQ2VGhmOExYUm5zLWV2NkZNVUY3RUtBRjNocFB2VVdOTDRZd9IBX0FVX3lxTE1RYWYzYmtHU1FCNi1MYXlPU09uOTBmdGxoS0dDZXdBTF9TTTNnS0JoOUoyYndFdWhmU1g1aFYxSGpnd2hBN0JQb2JtcTAzanVSdi1mRlhjWWtrZkV3U0RZ?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"30c02a9d9a7c12bcb5c5ec3496ef22c261314db5b8eda262df2f8a5e749087eb\",\"family\":\"cloid_invite\",\"run_id\":47381406996},{\"title\":\"LG전자, 이족보행 휴머노이드 ‘클로이드’ 첫 공개…CES 2027서 ‘피지컬 AI’ 청사진 제시 - 인더스트리뉴스\",\"source\":\"인더스트리뉴스\",\"published\":\"2026-12-01T01:08:58+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMickFVX3lxTE40eDJURi0yaTNwaWZZb3hHaHNpSEpuUWdDLWtSd2d1Z2tfNU83MFoycDJWQlFSc2V6blZMTkV4R1dGX2JXQnNLcU5lZWhnWkh2UF9QT3lESFVab2tteFRQNnZuSzBhdlYtd2JFYlJLcm9QUQ?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"5c9c77d8a739e9d23dcff92d8e1f346f44b0e6b8ce771febe862536a9ae9a3fc\",\"family\":\"cloid_invite\",\"run_id\":47381406996},{\"title\":\"삼성SDI, 미국서 LFP ESS ‘SBB 2.0’ 첫 출하…북미 공급 늘린다 - 테크월드\",\"source\":\"테크월드\",\"published\":\"2026-12-03T02:20:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiaEFVX3lxTE9mRmdXZXU4OFRqVmRtb0NrZFZoQW90S2lzS25NS2pIYVQ4X014aHphcUlUM1RaMHNFeW5OZ09BM19zMUJvN2FTdmVMTWtqSEZFOWZJX0V3SEhsaUdXTWZ6Ni1lR25rMXNf?oc=5\",\"group\":\"ess_battery\",\"key\":\"906113e24c3b6f547e68a8016881be74b620a0f756e431c8e89e8d9eafccd4b2\",\"family\":\"sdi_first\",\"run_id\":47386883161},{\"title\":\"삼성SDI 'LFP ESS 솔루션' 美 시장 공략 - 파이낸셜뉴스\",\"source\":\"파이낸셜뉴스\",\"published\":\"2026-12-03T09:30:26+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiWkFVX3lxTFAtajVPOG55cGIyQUFRZGZmSGVZU2RDc1JiaW1FWDJIaWN3Qklzd2dhM0NqanE4cXUzdWo1b19iMG1wRy1TRm4xeTNyUDExYnNIWHgtcE9ncjBKQQ?oc=5\",\"group\":\"ess_battery\",\"key\":\"b60fbda70d2ecc63f8230dadd4b123693cde338b18dd015f36613423a0b4b2fc\",\"family\":\"sdi_first\",\"run_id\":47386883161},{\"title\":\"LG전자, 휴머노이드 로봇 '클로이드' 첫 공개…피지컬 AI 비전 제시 - 초이스경제\",\"source\":\"초이스경제\",\"published\":\"2026-12-01T03:08:30+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMicEFVX3lxTE1PU1VUZy1NbmsyWlowOEFZTFJKMHZhYVFrTGZoRnVVbldlaXNENWsyQnRkbllmRmh5NDd4VnRqVDcwSmJRMG1pakwwT3U0M0dVSExBQzdwczRFX0JHbTliU05TRW5tUy0wQloxdjJFcWbSAXNBVV95cUxNQktoMUJNZFVJeGlQeGYycEZ0VGVTTFVlRFNUMjZUcFl5a3R5VG4yZ1FmRVFDRnpiakYwZVlQZUdkdDY1V2phRWIycXRzTGIzeG5QRnhWc1VyMXAtVVd5TTh2THlUdGVrRUdON0lxWTdLSllZ?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"99c19ccd8d2ed26ca41f5d70e23e45c7a130b4da0be915249009586a73cd2e20\",\"family\":\"cloid_invite\",\"run_id\":47386883161},{\"title\":\"LG전자, CES서 휴머노이드 ‘클로이드’ 공개 - IT조선\",\"source\":\"IT조선\",\"published\":\"2026-12-01T01:45:11+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMidEFVX3lxTE5kUkNsWWpOelFIYVhrTHFhNHdManFVUTE1YmwxWWtrNjVLSWViOUppQjh4N0xKc0I2dFByV0NxU0x3bWNWa09HSjFqYVF6bEJvNktvX0pGblZvT3RlSF81VEptbGppWUQwZHdDV2JScUU3RkpP0gF0QVVfeXFMTmRSQ2xZak56UUhhWGtMcWE0d0xqcVVRMTVibDFZa2s2NUtJZWI5SmlCOHg3TEpzQjZ0UHJXQ3FTTHdtY1ZrT0dKMWphUXpsQm82S29fSkZuVm9PdGVIXzVUSm1samlZRDBkd0NXYlJxRTdGSk8?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"7cfb34ce573261129057913468bbd83820eeb804541534b9aff67c3569683bb1\",\"family\":\"cloid_invite\",\"run_id\":47386883161},{\"title\":\"LG전자, CES 2027서 피지컬 AI 비전 공개…휴머노이드 '클로이드' 첫선 - 더트래커\",\"source\":\"더트래커\",\"published\":\"2026-12-01T01:26:47+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiWEFVX3lxTFBrMS1KNUdEanRFZDZHN3VRTVVPUzEyQ3VXdWVxS1BWT2FpTENNdVhqbGZURmxnVEo2RDVwUkU1UnpqOWUwRlhqM1lobWkzWE1LeG1Pa0MyUlQ?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"3fef372fbbeb5a106c66de437a3f7c10888251482d1dfdce0bb01141bcbe45b8\",\"family\":\"cloid_invite\",\"run_id\":47386883161},{\"title\":\"LG전자 클로이드 두 발로 선다···CES 2027에서 첫 공개 - 녹색경제신문\",\"source\":\"녹색경제신문\",\"published\":\"2026-12-01T01:00:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiaEFVX3lxTE12VzFxSWgybkJ3bmtacjVjTGg3bUdta0lBYlNkak5kaVhsVVdrbXE5dG5PYnRyS1hpQnd6R0tqNmpBX1VDM3FiYnhhRlNFLXNaVW5WSFFhNW84LXNBTEJ3MVNvdU5hSWs1?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"e5e7ef6a7a8383a8b1cddb75b31d25afa3b38dcf683630bca7b65d03639a8d5f\",\"family\":\"cloid_invite\",\"run_id\":47386883161},{\"title\":\"'CES 2027' LG전자, 두발로 걷는 로봇 '클로이드' 선보인다 - 신아일보\",\"source\":\"신아일보\",\"published\":\"2026-12-01T01:00:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMicEFVX3lxTE02NThXNkQ3aGtOQ0lUaTh2eHhESWVrYTA4dFd1WGpTSXd3T2piRXZISi0weUZKZTlPNmt3em9oZDY2Vm9RZEdSOUNnNWl2cTJrV1VQZTJtTVh0LUI5OHNBanQ2WGZfU3pKdllORHNuV1Y?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"8def45970cd0eb58f6a13dd8129218d3a6e25be597da461f4bef7b5f35440734\",\"family\":\"cloid_invite\",\"run_id\":47386883161},{\"title\":\"LG전자 휴머노이드 ‘클로이드’, CES 2027서 존재감 드러낸다 - 테크월드\",\"source\":\"테크월드\",\"published\":\"2026-12-01T01:00:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiaEFVX3lxTE9DS3FTRGtwa29vRGJyRVNleHZPTHljTVp0Y0JTMlFTZ3hORm81azlBUXFrM3pCd3hJT0VRTWt3SnV6MmtWQWk1SlZ5RFBWeS04d1ZMWTBGTnNteXlSZWVyb0FQM0xtQ2hT?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"5cedca8f9cd920ee47302a2122ac868342f567a993b49a4dde82c5d32c7223cd\",\"family\":\"cloid_invite\",\"run_id\":47386883161},{\"title\":\"삼성SDI, 미국서 LFP ESS 솔루션 첫 출하…북미 공급 본격화 - Chosunbiz\",\"source\":\"Chosunbiz\",\"published\":\"2026-12-03T01:29:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMihAFBVV95cUxQdERjcFdBMHp2b0k2VlZZRHM2Mlh0am5OZkFOaWoxMjhuTnVZQzBVMXgzYXN5aTFPRHdHb0g1UGhjSV9Ia29sNlU2Y1F2WndybXBRTHZvZEhvU3J5UVI4Q3BoWElJUGVSblZsRGZ2WFp0S0xHbFJCYWJSS0dTN2JoQzRtZ2rSAZgBQVVfeXFMTUpfdWd3b25EalR4TkYyNDE3cVY0Y2lLVjlYbXhTMUhIZVo4c0hVaHBwMHVOS3MtV3J1eGRUNU4wdHNKRXp0b2hRREhtRkN6R1ZiQUZDWFJYdTZWSGlrWkd6UTlZX3NtNUVnZXR3UEJBano3cjYxS0xkMGYtZEhmWE1MLUhFRVJCX1kyVzMtZDhqTy1XZ2dlNEM?oc=5\",\"group\":\"ess_battery\",\"key\":\"2c9bb3e69ddab07ce52a0be617b15d41ec055d169ca42b83e2471dddb5911d55\",\"family\":\"sdi_first\",\"run_id\":47450090180},{\"title\":\"삼성SDI, 美서 LFP ESS 솔루션 첫 출하···수익성 개선 속도낼까 - 시사저널e\",\"source\":\"시사저널e\",\"published\":\"2026-12-03T06:52:46+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMickFVX3lxTE9xODdVOE1BR0hlRUtnX3E3SnlJWVRLbDhFeHFEU2lYM2RDUDJ2Vkducm84SEdWOWEta2xOb3NjWU9VdmdiMnhST1dxUVowVExFZGEwWjFmYXI3bVVkUjI2SUt2SXdIOXppNXJ0VmZ3U1NOQdIBdkFVX3lxTE43cVo2RXcyZW5DTFBlSXhxSlg1SkQ3cXlGaGFETHJXcHNtaGJhd1ppNXhJODBZQkhsdkpaZHRoUHliNEJDVXNSX2k2QzJJbUtuSU16NnpEMWZGdEJvbVQ2UGFuWGgyTWdKdFRtWldfbXpMXzBSWVE?oc=5\",\"group\":\"ess_battery\",\"key\":\"4be4870279657af5f3500abf562d669fafbc8eb88d1e84487b1eab4f6f218d9d\",\"family\":\"sdi_first\",\"run_id\":47450090180},{\"title\":\"LG전자, 두 발로 선 휴머노이드 ‘클로이드’ 모습 첫 공개… CES서 피지컬 AI 비전 발표 - Chosunbiz\",\"source\":\"Chosunbiz\",\"published\":\"2026-12-01T01:02:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiggFBVV95cUxOWDk0Q1VFMlBZcFBrV2szdUpVOHE1YlRCVGpERWNxYk4xUkZOSWstVXd4U3pXY2U0dU90NEhIMFhkUmszNGdpbGJjNGpYdE9WNjFlc2VhVGxLTnI3SDE0SEFvMF9uNkRtQ0FJaHo2U3dnZWxyd1dKdmY2ejJhTHE2a0VB0gGWAUFVX3lxTE5zbUFXYnFFdVlzUjlNQ3hiUzl3ZE55Um5SS3NGWXlTWWduZG5LanNDODhERnlCZUpMamZzUi1FM0F5dHpLU3AzcjZDb2J1MC1xMEFCZXhLaEpPZ1hLeFgxc1ZudXVpUDVFdUszNTV3bTdHdjlENWJnX2Joa0VWbTFEaXZteTRPSE5KdFlKUzVkRm1ZdUg1dw?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"cd5a5fb2f52b5368aa900fa5225e47d5a581c220e3ea7b6eceefe5514c1bac8d\",\"family\":\"cloid_invite\",\"run_id\":47450090180},{\"title\":\"LG전자, CES 2027서 이족보행 클로이드 공개 - 지디넷코리아\",\"source\":\"지디넷코리아\",\"published\":\"2026-12-01T01:00:04+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiVkFVX3lxTE0yZUNUdHZySTZDeTZVbXVqeG1DZk5RZzNkdXhLanNQRHFFN3VDcUZ5ckhXbmRUeG94ZkF3dS15WkptbXVkUTMwY3pYNWhvZWlxV0x6bTRR?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"cc2e90998c0f4477194d2db8f9a467e4537859d1a502aadef9ca1237b27ca59f\",\"family\":\"cloid_invite\",\"run_id\":47450090180},{\"title\":\"두 다리로 선 `클로이드`…LG전자, CES 2027서 피지컬 AI 비전 제시 - 디지털데일리\",\"source\":\"디지털데일리\",\"published\":\"2026-12-01T01:00:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiZEFVX3lxTFBBc0lOSUlNcWc4aUxMSmNDTHkzWHFCdFB1VkVjZkxiRWFxMC0zTUM2Y0hlbHpPUzE5RlpLeFAzM2hBTVM4OVVjdElDSEVhcFdvVjNjblZ4ejFNRmdnWFhpZjgtNlY?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"8bb3c55da336461e16543ca6e0f6fce7fb61da35c7cfc5b973591648a22a1018\",\"family\":\"cloid_invite\",\"run_id\":47450090180},{\"title\":\"K배터리 美 ESS 생산 본격화…북미 시장 정조준 - 머니투데이\",\"source\":\"머니투데이\",\"published\":\"2026-12-03T05:03:28+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMickFVX3lxTE1fc2JJWmpaa1R1c1JFSHZBa3VkWmVPZTVjTmRpcWVhM2NjWnNFcS1QZU9NWnJMOFdFbFUwMDBwZE80cC0xQVd2R2FsZFE3eWR2aEdhNHUxVXE1LUFzejUxWG10QjAxQzF4V0lPUkgxc3Zrd9IBckFVX3lxTE1fc2JJWmpaa1R1c1JFSHZBa3VkWmVPZTVjTmRpcWVhM2NjWnNFcS1QZU9NWnJMOFdFbFUwMDBwZE80cC0xQVd2R2FsZFE3eWR2aEdhNHUxVXE1LUFzejUxWG10QjAxQzF4V0lPUkgxc3Zrdw?oc=5\",\"group\":\"ess_battery\",\"key\":\"eacbadce3d376b6a45e7b84fe76943f24077267953382df2aad88801fc731895\",\"family\":\"k_battery_combo\",\"run_id\":47450090180},{\"title\":\"삼성SDI, 美서 LFP ESS 'SBB 2.0' 출하 - 전자신문\",\"source\":\"전자신문\",\"published\":\"2026-12-03T00:25:58+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiTkFVX3lxTE1mNjVnOUlDVDBTdE9JOGllZUdGZjdacUY0XzdPQXhRSjNaUVI4RjBHMnhKR0NlamRwZTN1MFpsR0ZoQVV6RzJmdldMOXRqZw?oc=5\",\"group\":\"ess_battery\",\"key\":\"c9f07e8e9cb4219f0424908321ab8be2e86be911df9ea67e14db1025314004bf\",\"family\":\"sdi_first\",\"run_id\":47450090180},{\"title\":\"삼성SDI, 美서 LFP ESS 양산 출하…북미 공급망 구축 - 더트래커\",\"source\":\"더트래커\",\"published\":\"2026-12-02T23:07:20+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiWEFVX3lxTE9tU2pZemxYVWdFWnpfclN0X25NelVmNWxFeHo2eGlPQkhHd2Z2VFdxZm9Pay11c21OdHJEaDN2TWN3d1NyWmF2MzZ3YmRyUFpsU01TWWZyZm4?oc=5\",\"group\":\"ess_battery\",\"key\":\"0c0ed72b966b0a3a0bc1f2cc44e8f9b8bf504aef6d65c444deea53a10090b40e\",\"family\":\"sdi_first\",\"run_id\":47452250398},{\"title\":\"머스크 “테슬라 미래 매출 80%는 로봇”…2027년 옵티머스 대량생산 - 블록미디어\",\"source\":\"블록미디어\",\"published\":\"2026-12-04T04:21:25+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiWEFVX3lxTE5EYmxZQ3E3NjBTOHZrMmFoLXhPWUoxdmxZclpONnBtRUlzSmpDcE1Eakc1YlU5RGNjTzRzcDFfenBjTWFLaXVKNklWUzd2YkxWQkZ1Q1Y5TnA?oc=5\",\"group\":\"tesla\",\"key\":\"b536c8973d729baaa6c75ce8fc2a4805b135880e95a4be05b7490b58d485f5f4\",\"family\":\"musk_agm\",\"run_id\":47452250398},{\"title\":\"삼성SDI, 美서 LFP ESS 솔루션 'SBB 2.0' 첫 출하 - 디일렉\",\"source\":\"디일렉\",\"published\":\"2026-12-03T02:54:35+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiZkFVX3lxTE5PTTdaUHA5Yk5VcHV6UFpCYkhad1NqaUx1dXBvMDU3OG9ZcGlUSV9CVXc1eG94aUlHRjRiX0paTHdJWklEWVRlS1BuSElxMW1Xdk1oTXJ5MDB1MTJOUzdpdERGRk9idw?oc=5\",\"group\":\"ess_battery\",\"key\":\"cd54643d01d2493c9a96009e16dd7ba1c3864511add24844ed171e3fd57f6010\",\"family\":\"sdi_first\",\"run_id\":47452250398},{\"title\":\"LG전자, CES 개막 하루 전 '이족보행 클로이드' 공개한다 - 뉴스웍스\",\"source\":\"뉴스웍스\",\"published\":\"2026-12-01T01:00:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMib0FVX3lxTE5aeEljUU56dWV0Z3A0MHpPSUcxTGFpbk1uRC1DeXVHdENSUVRLQ2FFazYwOE5HaElZNjZKemRWaHRYd256a1dFc0NBZUZGaVFPcXdvVXBPUkhHd1JVeDk4WVV4eHVsWVNDNjhtRVJWUdIBc0FVX3lxTE1nN0syUFQ2SnpicXlUb0xBeWxsN1YtUEhfamNiVG5yWFdLMXpJbHQ5dHdpU2hxOGhqQzBuXzZyNnk0MXo4aXJQTmpKc0hiOFY0T0NwX0dJVzktcFdCWHZfVGpMekZ2UEVCcC1tUDNnOG14SmM?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"1a95630e2ad8ced938d857b93d2961854880d6026546e38001988559908ac5f1\",\"family\":\"cloid_invite\",\"run_id\":47452250398},{\"title\":\"LG전자, 이족보행 클로이드 첫 공개…CES서 피지컬 AI 비전 예고 - 라이센스뉴스\",\"source\":\"라이센스뉴스\",\"published\":\"2026-12-01T01:00:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMia0FVX3lxTE10ZE52aGMwMGNUQ2Z6Z1F4c1VYUHBPbVhQNWNIcmdJSHlTdkxNaVo5TF93QVpiaFlsSXRvbmFfRmhwNHJKcHNMZnVkUF9fUVFveF9ScUFFQkprTUFmcHBfRnhNckQ2UTQ1R1RB?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"a48870e32a36f6d05c0d0459f7cda36a058e0217c6cdc346017020326aff3196\",\"family\":\"cloid_invite\",\"run_id\":47452250398},{\"title\":\"LG전자, CES 2027서 피지컬 AI 비전 공개…이족보행 클로이드 첫선 - PRESS9\",\"source\":\"PRESS9\",\"published\":\"2026-12-01T01:00:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiZkFVX3lxTFBEVm05ZTdIWXBJTFFhVjVTSnl2ekJSNkNoRV8tSmtZYlVROUpsQW00NjV2YTBTNGREQmZERGVHRHplNnczY2FNd2pUZjhMSHlrSDBLZHVfeWIzcEdxTWlMdXBVM1VEQQ?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"241d90994964dfd68cfb978cdf6aee48e001d1e1ac2b7acab2ee74738faef8a5\",\"family\":\"cloid_invite\",\"run_id\":47452250398},{\"title\":\"“두 발로 선 ‘클로이드’”… LG전자, CES 앞두고 ‘피지컬 AI 비전’ 제시 - 뉴시안\",\"source\":\"뉴시안\",\"published\":\"2026-12-01T00:18:17+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMibEFVX3lxTFBrU1pOWmVyalpybFg1aEN2OEpzek9wVERockNaZEhNbjdHOERWa0NBOGxpbWRPdEl1NWlUSnhiTDdoOUk5ZDZvN0JMQm9KYl9jX3FreF9mLXVLNEZoQ2xkdm80bDQtSVNJUWhwTw?oc=5\",\"group\":\"lg_factory_loop\",\"key\":\"b2ff15d005a60cabe99bc9ce1c6761c00dda3ca396a83d4e7e7c4c6020955cd7\",\"family\":\"cloid_invite\",\"run_id\":47452250398},{\"title\":\"삼성SDI, 美서 LFP ESS 첫 출하…북미 시장 공략 본격화 - 뉴스핌\",\"source\":\"뉴스핌\",\"published\":\"2026-12-03T00:17:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiXEFVX3lxTE1abF9WQk40ZmI0bG0yajlSQUJPMUxuWWxBelBodlF5bDVkRDNZdkFaRUdUWWMxSnlfR1ZrNDhqWHRXcEw0RWdHRUtLQ0lDRW1TRXRzQS0ySXV0WWd3?oc=5\",\"group\":\"ess_battery\",\"key\":\"b742424aa34f1649ee525aaf6daa1afc83127aff99b67a689cc86d71bf1f673f\",\"family\":\"sdi_first\",\"run_id\":47452250398},{\"title\":\"삼성SDI 한·미 ESS 수주 확대…국내 입찰 63% 확보 - 자본시장뉴스\",\"source\":\"자본시장뉴스\",\"published\":\"2026-12-05T00:30:00+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiZ0FVX3lxTE5mbXlrUnVoSFc1dGpVeEtBTlpHRzFpb0VTQjlOUE1GNUQzQWg1NElwZVp1YkhmUG8wTUZDbWZLb0ZnbGxnUUU1QW9zQlpfVXBwS1F2enE0NU5BbkdSMUVRT0JhWDBzRVU?oc=5\",\"group\":\"ess_battery\",\"key\":\"bd03032369ddb5e710ad6030cb4ae805443efb8804d5e35a7465f1078c49bf27\",\"family\":\"sdi_jabon_combo\",\"run_id\":47494797241},{\"title\":\"삼성SDI, 美서 LFP ESS 설루션 'SBB 2.0' 첫 출하…LFP로 소재 다변화 - 뉴스1\",\"source\":\"뉴스1\",\"published\":\"2026-12-03T00:24:24+00:00\",\"link\":\"https://news.google.com/rss/articles/CBMiZEFVX3lxTFBlS2M4am95VnpkMG1jck1wTEN3RTNfNDBfQ3Nsb2YyNU1rTWdBcmRzOUFlRkQ5dTRIWmMxZWptQ0RLdXJvRjRNdjdpckVwNVRYRXhIcG03clUyTTIzU2p2bXVLeGw?oc=5\",\"group\":\"ess_battery\",\"key\":\"6421456df576d0f5608507161eccb024bdca53fdcfff585e7e5a9bfd0b25fcd8\",\"family\":\"sdi_first\",\"run_id\":47494797241}]")
KST = dt.timezone(dt.timedelta(hours=9))
CANONICAL = {}
for _row in RECORDS:
    CANONICAL.setdefault(_row["family"], _row["key"])
HISTORICAL = {x["key"] for x in RECORDS}
GROUPS = {"lg_factory_loop", "ess_battery", "tesla"}
CUTOVER = dt.date(2026, 12, 6)

# Source facts reviewed on Dec 5, not a claim of fresh online validation at
# every subsequent run. Preserve known date, stage, customer, units, and
# unknowns. These facts never manufacture a new event or mark a send complete.
FACTS = {
 "sdi_first": (
  "삼성SDI 12/3 공식 발표·파이낸셜뉴스 12/3 대조(12/5 검토)",
  "12/2 미국 현지 스텔란티스 합작법인 스타플러스에너지(SPE·인디애나 코코모)에서 SBB 2.0 첫 양산 출하. 10월부터 생산한 273Ah 각형 LFP(리튬인산철) 셀 탑재. 셀 간 열전파 방지, UL 대형 화재시험 통과, AI 이상진단 SBI 적용. 미국에서 NCA(니켈·코발트·알루미늄)와 LFP ESS 모두 생산 가능. 11월 주피터파워 16GWh 및 AOP 공급계약은 기존 계약이지 이번 신규 수주가 아님.",
  "첫 출하량·평균판매단가·실제 고객별 매출은 미공개. 출하→검수·매출·현금 회수, 현지 가동률·안전·보증비용 확인.",
  "https://news.samsungsdi.com/ko/click?seq=533",
  "https://www.fnnews.com/news/202612030826135425"),
 "cloid_invite": (
  "LG전자 12/1 공식 발표·연합뉴스 12/1 대조(12/5 검토)",
  "12/1 CES 2027 초청장 이미지에서 이족보행 기반 클로이드(CLOiD) 외형 첫 공개. LG 월드 프리미어는 2027/1/5 오전 8시 미국 라스베이거스 현지(한국 1/6 오전 1시) 예정, 미디어·파트너 약 1천명 초청. 류재철 대표가 피지컬 AI 비전을 발표할 계획.",
  "초청장·행사 예고는 실제 보행·작업 성공률, 고객 검증·상용 양산·수주가 아님. 현장 시연, 안전, 액추에이터 외부 고객 계약은 별도 신규 사건으로 추적.",
  "https://www.lge.co.kr/story/newsroom/236255",
  "https://www.yna.co.kr/view/AKR20261201042800003?section=industry%2Felectronics"),
 "hanseong": (
  "산업부 12/3 공식 발표·교수신문 12/4 및 뉴데일리 12/5 대조",
  "12/3 상생형 로봇 데이터팩토리 개소·산업부-LG전자 업무협약. 2030년까지 9개 산업군·30개 표준공정에서 6만 시간 동작 데이터 생산 목표, M.AX 로봇 분과에 무상 제공 계획. 한성대는 공동 연구개발기관으로 종이컵 쥐기 기술 시연, 디지털 트윈·데이터 품질관리·실패 및 복구 데이터 생성·RFM(로봇 기반모델) 성능 검증 담당. 3월 산학협력 업무협약은 기존 사실.",
  "기존 데이터 10만 시간 목표와 이번 상생사업 6만 시간 목표를 합산하거나 실제 로봇 가동시간으로 단정하지 않음. 양산·계약·매출 미확인.",
  "https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/172489/view?mno=&pageIndex=2",
  "https://www.kyosu.net/news/articleView.html?idxno=213256"),
 "musk_agm": (
  "12/3 테슬라 주주총회 공식 영상 존재·12/4 블록미디어 보도 대조; 발언 전문 직접 확인 제한",
  "12/3 미국 현지 주주총회 보도 기준, 옵티머스 2027년 4분기 대량생산 목표, AI5 반도체 2027년 2분기 양산 목표. 장기 매출 구성 로봇 80%, 사이버캡 15%, 자동차·에너지 등 5% 전망.",
  "경영진 목표이지 확정 생산량·매출이 아님. 첫 생산, 생산라인, 주간 생산량·수율, 실제 주문·판매를 분리하고 새 일정 변경은 별도 사건으로 추적.",
  "https://www.youtube.com/watch?v=HuN0vGI3xok",
  "https://www.blockmedia.co.kr/archives/1174417"),
 "sdi_newsis_combo": (
  "뉴시스 12/4 종합 기사·삼성SDI 12/3 및 8/11 공식 발표·기후부 11/26 대조",
  "12/2 미국 SBB 2.0 첫 출하는 양산 실행. 시너지셀즈 GM 지분 49.99% 인수 계획은 8/11 발표, 지분 인수 완료는 11/16 분기보고서 검색 색인·12/4 보도 기준이며 공장 준공은 2027년 말 전망. 국내 3차 ESS 우선협상 선정(11/26)은 삼성SDI 751MW/1,194MW(62.9%), SK온 443MW(37.1%) 보도. 신규 수주·최종 낙찰·출하를 구분.",
  "12/4 예정 최종 낙찰 결과 공식 원문 미확인. GM 단독법인 공장 확정 투자·실제 가동률·수주와 단가 확인. 이미 발표된 사실을 12/4 신규 사건으로 합산하지 않음.",
  "https://www.newsis.com/view/NISX20261204_0003895883",
  "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156791125"),
 "sdi_jabon_combo": (
  "자본시장뉴스 12/5 검색 색인·뉴시스 12/4 본문 및 기후부 11/26 대조; 자본시장뉴스 직접 열람 제한",
  "3차 국내 ESS 우선협상 선정은 11/26 총 1,194MW·14곳, 삼성SDI 751MW(62.9%)·9곳, SK온 443MW(37.1%)라는 11/27 보도와 일치. 63%는 3차 물량 비중이며 1~3차 누적 삼성SDI 약 60%와 다름. 미국 SBB 2.0 첫 출하 및 시너지셀즈 49.99% 인수도 각각 기존 사건.",
  "12/4 최종 물량 확정 원문은 아직 별도 확인 필요. 정부 선정→사업자 계약→배터리 발주→납품·매출을 구분; 12/5 기사 날짜만으로 새 수주 판정 금지.",
  "https://m.korea.kr/briefing/pressReleaseView.do?newsId=156791125",
  "https://www.yna.co.kr/view/AKR20261127043500003?section=industry%2Fenergy-resource"),
 "k_battery_combo": (
  "머니투데이 12/3 본문·LG에너지솔루션 8/19 공식 발표·SK온 8/31 계약 보도 대조",
  "삼성SDI 첫 SBB 2.0 출하 외 산업 비교: LG에너지솔루션 북미 ESS 생산거점 5곳, 2026년 말 LFP ESS 생산능력 50GWh 이상 목표(8/19 기존 공식 발표). SK온 조지아 ESS 전환·2027년부터 고객 공급 계획, 네오볼타 파워 2027~2031년 9GWh 공급계약(8월 기존). 플랫아이언 1GWh 계약 및 추가 6.2GWh 우선협상권은 기사 기준, 확정 계약과 분리. 미국 인허가 법안 하원 가결·대통령 서명 전 및 태양광 추가 167GW 전망은 12/3 기사 기준, 최신 입법 상태 별도 확인.",
  "산업 종합보도에 포함된 독립 신규 계약·실적은 따로 추적. 기존 증설계획·우선협상·시장 전망을 모두 신규 확정 수주로 처리하지 않음.",
  "https://www.mt.co.kr/industry/2026/12/03/2026120313153065465",
  "https://www.lgensol.com/kr/company/newsroom-detail?seq=8778")
}
def _plain(value):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", html.unescape(str(value or "")))).strip()

def _title(item):
    t = _plain(item.get("title"))
    src = _plain(item.get("source"))
    if src and t.endswith(" - " + src):
        return t[:-len(src)-3].strip()
    return t

def _compact(value):
    text = unicodedata.normalize("NFKC", _plain(value)).casefold()
    text = text.replace("美", "미국").replace("韓", "한국").replace("samsungsdi", "삼성sdi")
    return re.sub(r"[^a-z0-9가-힣]", "", text)

def _day(item):
    try:
        stamp = dt.datetime.fromisoformat(str(item.get("published") or "").replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            return None
        return stamp.astimezone(KST).date()
    except (TypeError, ValueError, OverflowError):
        return None

def _redundant(item):
    title, source = _compact(_title(item)), _compact(item.get("source"))
    allowed = {"", title, title+source, title+source+source, source+title}
    return all(_compact(item.get(f)) in allowed for f in
               ("description", "summary", "body", "content", "article_text"))

def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def _identity(item):
    return (_compact(_title(item)), _compact(item.get("source")), _day(item))

EXACT = {_identity(x): x for x in RECORDS}
MATERIAL = re.compile(
 r"최종\s*(?:낙찰|확정|계약)|추가\s*(?:공급|수주|발주|계약)|신규\s*(?:고객|수주|계약)|"
 r"공급계약\s*체결|(?:계약|일정|물량|전망|생산목표).{0,24}(?:변경|상향|하향|취소|연기|지연|해지)|"
 r"실제.{0,20}(?:작업\s*시연|납품|가동|매출)|(?:고객|성능)\s*(?:승인|검증)\s*(?:완료|통과)|"
 r"별도\s*(?:계약|공장)|\b(?:new customer|additional order|final award|revised schedule|cancelled)\b", re.I)
OFFICIAL = {
 "https://www.lge.co.kr/story/newsroom/236255": ("cloid_invite", dt.date(2026,12,1)),
 "https://news.samsungsdi.com/ko/click?seq=533": ("sdi_first", dt.date(2026,12,3)),
 "https://www.samsungsdi.co.kr/sdi-now/sdi-news/5148.html": ("sdi_first", dt.date(2026,12,3)),
 "https://news.samsungsdi.com/global/articleView?seq=489": ("sdi_first", dt.date(2026,12,3)),
}

def family(item):
    day = _day(item)
    t = _title(item)
    c = _compact(t)
    # Exact original title/publisher/day is a verified fixture, but only
    # alias its headline-only version. A changed substantive body is not
    # silently consumed by an old headline hash.
    exact = EXACT.get(_identity(item))
    if exact and _redundant(item):
        return exact["family"]
    if day is None:
        return ""
    for field in ("link","original_url","canonical_url"):
        known = OFFICIAL.get(str(item.get(field) or ""))
        if known and day == known[1] and not MATERIAL.search(t):
            return known[0]
    if not _redundant(item) or MATERIAL.search(t):
        return ""
    if day == dt.date(2026,12,1) and "lg전자" in c and "클로이드" in c and (
        "ces" in c or "피지컬ai" in c) and re.search(r"공개|선보|첫선|비전|존재감|선다", t):
        if not re.search(r"양산|계약|수주|납품|설치|검수|완료|성능|가격|실증|시연", t):
            return "cloid_invite"
    if dt.date(2026,12,3) <= day <= dt.date(2026,12,5) and "삼성sdi" in c and "lfp" in c and "ess" in c and (
        "미국" in c or "북미" in c) and re.search(r"첫\s*출하|양산\s*출하|초도\s*출하|SBB.{0,8}출하", t, re.I):
        if not re.search(r"추가|신규|계약|입찰|최종|취소|지연|인수|준공|다른\s*공장|\d[\d,.]*\s*(?:GWh|MWh|억원|조원|대\b)", t, re.I):
            return "sdi_first"
    # The broad industry and mixed Korean/US summaries are intentionally
    # NOT aliases of first shipment. New final-award or factory milestones
    # must be processed by their existing upstream lanes.
    return ""

def _future_exact_key(item, old_key, upstream, group):
    day = _day(item)
    if not day or day < CUTOVER or group not in GROUPS or not _redundant(item):
        return old_key
    try:
        if urlparse(str(item.get("link") or "")).hostname != "news.google.com":
            return old_key
        source_host = urlparse(str(item.get("source_url") or "")).hostname or ""
    except ValueError:
        return old_key
    if any(source_host == h or source_host.endswith("."+h) for h in
           ("lge.co.kr","lg.com","samsungsdi.com","samsungsdi.co.kr","tesla.com","motir.go.kr","kpx.or.kr","dart.fss.or.kr","kind.krx.co.kr")):
        return old_key
    t = _title(item)
    normalized = _compact(t)
    if len(normalized) < 15:
        return old_key
    # Only replace a source-dependent fallback. The already-semantic
    # keys of verified milestones must not be overwritten.
    probe = dict(item, title=t+" - independent-media-probe",
                 source="independent-media-probe", description=t+" independent-media-probe")
    try:
        if upstream(probe) == old_key:
            return old_key
    except Exception:
        return old_key
    return _hash("robot|dated-exact-headline-v1|"+group+"|"+day.isoformat()+"|"+normalized)


# Dec-26 reviewed replay: Danawa's actual registration is 2025-11-04,
# despite a 2026-12-26 Google News RSS publication timestamp. KRX requested
# disclosure on 2025-11-03; the 2026-01-30 contract filing is a later stage
# with customer/amount withheld. This is NOT a new December negotiation.
# https://mauto.danawa.com/news/index.php?Work=detail&no=5916011
# https://kind.krx.co.kr/external/2025/11/03/000764/20251103001708/99812.htm
# https://news.einfomax.co.kr/news/articleView.html?idxno=4396486
SDI_TESLA_NEGOTIATION_KEY = "120d635a26174b73d0f4c45caebb87763fef0813d72fedfba93aceb8ce953a82"
SDI_TESLA_ORIGINAL_DAY = dt.date(2025, 11, 4)
SDI_TESLA_RSS_PATH = "/rss/articles/CBMipAFBVV95cUxOdEV2V0ltblVUaEMwLUxGT2J4c3lvcWJJOE5ycFYxVXA2Nm9fVFRCM2NTdDBaX0k1VHVnc3lHLTlTT0syRHZ5NDBQeXZoUHpMYm5WclA2UnFnaU5VOEFkMnpZQ3hycTNuMTRFWWw0dEZBMk1fY01WS3hVb2xzVjA4S085ZHRXd2FZcldERDBRZ2tRU2ltdi1lQlZ4LUU3bTItb1ZwOA"
SDI_TESLA_ORIGINAL_URL = "https://mauto.danawa.com/news/index.php?Work=detail&no=5916011"
SDI_TESLA_HISTORICAL = re.compile(
    r"(?:삼성\s*SDI|Samsung\s*SDI)", re.I)
TESLA_NAME = re.compile(r"테슬라|Tesla|特斯拉", re.I)
ESS_NAME = re.compile(r"\bESS\b|에너지\s*저장\s*장치|energy\s*storage", re.I)
THREE_TRILLION = re.compile(r"(?:3\s*조\s*원?|3\s*trillion\s*(?:won|KRW)|KRW\s*3\s*trillion)", re.I)
NEGOTIATION = re.compile(r"협상|논의|공급\s*추진|negotiat|supply\s+talks|in\s+talks", re.I)
NEW_STAGE = re.compile(
    r"재협상|협상\s*재개|추가\s*(?:발주|수주|공급\s*요청|구매\s*주문|계약\s*(?:체결|확정|협상))|"
    r"신규\s*(?:계약|발주|수주|공급\s*요청|고객)|"
    r"(?:공급|구매|납품)\s*계약\s*(?:체결|확정|서명|해지|취소)|"
    r"(?:계약|금액|물량|단가|납기|양산|가동|공급\s*일정).{0,24}(?:증액|감액|상향|하향|변경|연기|지연|취소|해지)|"
    r"첫\s*(?:납품|출하|공급)|초도\s*(?:납품|출하)|"
    r"(?:양산|가동|공급|납품|출하)\s*(?:개시|시작|완료|확정)|"
    r"(?:장비|설비)\s*(?:반입|설치|발주)|"
    r"\b(?:renegotiat\w*|resum\w*\s+talks|new\s+contract|additional\s+order|contract\s+signed|first\s+shipment|"
    r"production\s+(?:starts?|started|begins?|began)|revised\s+schedule|cancelled)\b",
    re.I,
)

def _new_stage(item):
    # A bare repeated headline does not prove a fresh negotiation. Preserve
    # a genuinely changed title or nonredundant body for existing source and
    # stage gates; don't promote a speculative "could be expanded" phrase.
    title = _title(item)
    if NEW_STAGE.search(title):
        return True
    for field in ("body", "article_text", "content", "summary", "description"):
        body = _plain(item.get(field))
        if body and _compact(body) not in {_compact(title), _compact(title + " " + str(item.get("source") or ""))}:
            if NEW_STAGE.search(body):
                return True
    return False

def _sdi_tesla_original_link(item):
    from urllib.parse import parse_qs
    for field in ("link", "original_url", "canonical_url"):
        try:
            u = urlparse(str(item.get(field) or ""))
            host = (u.hostname or "").lower()
            if host == "news.google.com" and u.path == SDI_TESLA_RSS_PATH:
                return True
            if host in {"auto.danawa.com", "mauto.danawa.com", "www.auto.danawa.com"}:
                if parse_qs(u.query).get("no") == ["5916011"]:
                    return True
        except ValueError:
            continue
    return False

def historical_replay(item):
    """Reviewed same-event evidence, not a blanket title/company block."""
    if _new_stage(item):
        return False
    if _sdi_tesla_original_link(item):
        return True
    title = _title(item)
    return all(p.search(title) for p in (
        SDI_TESLA_HISTORICAL, TESLA_NAME, ESS_NAME, THREE_TRILLION, NEGOTIATION))

def install_reprint_guard(base):
    """Final watcher-only guard, preserving all existing specialized lanes."""
    if getattr(base, "_dec26_reprint_guard_installed", False):
        return
    prior_key = base.key
    prior_select = base.select_diverse

    def key(item):
        if historical_replay(item):
            return SDI_TESLA_NEGOTIATION_KEY
        return prior_key(item)

    def select(items, seen, force, limit):
        # Filter before all downstream ranking/promotion and even FORCE.
        # Known replay is not a present high-signal event in a force summary.
        # Retain its real previously delivered key; never edit state/history.
        remaining = []
        rejected = 0
        for item in items:
            if historical_replay(item):
                rejected += 1
            else:
                remaining.append(item)
        if rejected:
            print("ROBOTIS reviewed historical replay blocked: "
                  + str(rejected) + "; original 2025-11-04; RSS date is not event date",
                  flush=True)
        return prior_select(remaining, seen, force, limit)

    base.key = key
    base.select_diverse = select
    base._dec26_reprint_guard_installed = True

def install(base):
    if getattr(base, "_dec05_integrity_installed", False):
        return
    previous_key = base.key
    previous_query = base.query_news
    previous_group = base.topic_group
    retry_lock = threading.Lock()
    remaining = [24]
    def key(item):
        old = previous_key(item)
        f = family(item)
        if f:
            return CANONICAL[f]
        exact = EXACT.get(_identity(item))
        body = " ".join(_plain(item.get(x)) for x in ("description","summary","body","content","article_text"))
        if exact and old in HISTORICAL and not _redundant(item) and MATERIAL.search(body):
            return _hash("robot|dec05-substantive-update-v1|"+exact["family"]+"|"+_compact(body))
        group = previous_group(" ".join(str(item.get(x) or "") for x in ("title","description","source")))
        return _future_exact_key(item, old, previous_key, group)

    def query(q):
        try:
            return previous_query(q)
        except (urllib.error.URLError, TimeoutError, ConnectionError, ET.ParseError) as exc:
            # HTTP 429 is a provider rate limit, not permission for an immediate retry.
            # Leave it unresolved for the next scheduled scan (no false success).
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in {408,425,500,502,503,504}:
                raise
            with retry_lock:
                if remaining[0] <= 0:
                    raise
                remaining[0] -= 1
            qid = _hash(str(q))[:12]
            time.sleep(0.25)
            try:
                result = previous_query(q)
            except Exception:
                print("ROBOTIS scoped retry "+qid+" unresolved", flush=True)
                raise
            print("ROBOTIS scoped retry "+qid+" recovered", flush=True)
            return result
    base.key = key
    base.query_news = query
    base._dec05_integrity_installed = True

# Only touch the three observed generic-template lanes, not curated detail
# from other existing modules. Extra evidence URLs are permitted by the
# existing sender; original mapped article links remain unchanged.
GENERIC = re.compile(
 r"중국 공급조절·가격 반등|ESS 셀의 공급량·가격·세금|스마트팩토리에서 돈과 작업 데이터|"
 r"제조·물류 현장의 실제 데이터|일론 머스크가 Optimus 세대별")
def enrich_rendered(base):
    from robot_watch_delivery import _ARTICLE
    if not base.ALERT_PATH.exists() or not base.PENDING_PATH.exists():
        return
    original = base.ALERT_PATH.read_text(encoding="utf-8")
    if not original.strip():
        return
    pending = json.loads(base.PENDING_PATH.read_text(encoding="utf-8"))
    events = pending.get("last_selected_events") or []
    by_link = {x.get("link"):x for x in events}
    audit_path = Path(base.OUT_DIR) / "robotis_physical_ai_watch_candidates.json"
    audit = {}
    if audit_path.exists():
        audit = {x.get("key"):x for x in json.loads(audit_path.read_text(encoding="utf-8")).get("events",[])}
    matches = list(_ARTICLE.finditer(original))
    if not matches:
        return
    parts=[original[:matches[0].start()]]
    for i,m in enumerate(matches):
        end=matches[i+1].start() if i+1<len(matches) else len(original)
        block=original[m.start():end]
        links=[html.unescape(x) for x in re.findall(r'''href=["']([^"']+)["']''',block)]
        event=next((by_link[x] for x in links if x in by_link),None)
        if not event or event.get("group") not in GROUPS:
            parts.append(block); continue
        item=dict(event, description=audit.get(event.get("key"),{}).get("description_excerpt",""))
        f=family(item)
        if f and event.get("key")==CANONICAL[f]:
            grade,facts,risk,*urls=FACTS[f]
            block=re.sub(r"(?m)^<b>확인</b>[^\n]*",lambda _: "<b>확인</b>  "+html.escape(grade),block,count=1)
            block=re.sub(r"(?m)^💡 <b>핵심</b>[^\n]*",lambda _: "💡 <b>핵심</b>  "+html.escape(facts),block,count=1)
            block=re.sub(r"(?m)^⚠️ <b>체크</b>[^\n]*",lambda _: "⚠️ <b>체크</b>  "+html.escape(risk),block,count=1)
            extra=" · ".join('<a href="'+html.escape(u,quote=True)+'">검증자료</a>' for u in urls if u not in by_link and u not in links)
            if extra:
                block=re.sub(r'(?m)^(<a href="[^\n]+</a>)$',lambda x:x.group(1)+" · "+extra,block,count=1)
        elif GENERIC.search(block):
            # An RSS headline is not an article-body or official-source
            # verification. Retain existing analytical checks as checks,
            # and explicitly distinguish the actual evidence available.
            block=re.sub(r"(?m)^<b>확인</b>[^\n]*",lambda _: "<b>확인</b>  RSS 제목·배포정보 기준; 원문 전문·공식자료 직접 대조 미확인",block,count=1)
            desc=_plain(item.get("description"))
            if desc and not _redundant(item):
                # Excerpt, not an invented fact or a complete article.
                evidence="RSS 제공 요약 일부(원문 전문 아님): "+desc[:120]
                if len(desc)>120: evidence+="…"
            else:
                evidence="기사 제목에서 확인되는 사건 단계만 반영; 계약·수량·일정·실적은 원문 확인 전."
            if event.get("group") == "ess_battery" and not re.search(r"중국|China|CATL|중국산|Chinese", _title(item), re.I):
                # Avoid attaching a China-supply thesis to an unrelated ESS
                # headline. Source grades, checked facts, and links stay intact.
                block=re.sub(r"(?m)^💡 <b>핵심</b>[^\n]*",lambda _: "💡 <b>확인된 내용</b>  "+html.escape(evidence)+"\n<b>추적 기준</b>  고객·공급사·제품·계약 단계·물량·일정의 실제 변경을 원문과 공식자료에서 확인합니다.",block,count=1)
                block=re.sub(r"(?m)^⚠️ <b>체크</b>[^\n]*",lambda _: "⚠️ <b>체크</b>  협상·계약·양산·출하는 별개이며, 제목만으로 신규 수주나 매출을 확정하지 않습니다.",block,count=1)
            else:
                block=re.sub(r"(?m)^💡 <b>핵심</b>\s*([^\n]*)",lambda x:"💡 <b>확인된 내용</b>  "+html.escape(evidence)+"\n<b>추적 기준</b>  "+x.group(1),block,count=1)
        parts.append(block)
    revised="".join(parts)
    if revised!=original:
        base.ALERT_PATH.write_text(revised, encoding="utf-8")
