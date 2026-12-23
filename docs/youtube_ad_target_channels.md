# HoopStat 유튜브 광고 맞춤타겟·게재위치용 채널 리스트 (2026-12-23)

> 출처: Cloud SQL `games`(`youtube_url`·`tournament`·`category`·`scoresheet_memo`) + 저장소 `campaign_video_queue.json`. 읽기 전용 SELECT만 사용.
> 용도: Google Ads 동영상 캠페인의 **게재위치(YouTube 채널) 타겟팅**, 또는 맞춤 세그먼트의 참고 채널 목록.

## 1. 요약

| 항목 | 수치 |
|---|---|
| 수집 채널 수 | **483개** (채널 URL 확보 474개) |
| 기준 영상 수 | **4,857개** (DB 적재 4,132개 + 대기열 파일에만 있는 725개) |
| DB 영상 중 채널 확인 불가 | 94개 (비공개·삭제·임베드 차단으로 조회 불가) |
| 영상 10개 이상 채널 | 67개 — 전체 영상의 80% |

**주력 종별별 채널 분포**

| 주력 종별 | 채널 수 | 수집 영상 수 |
|---|---:|---:|
| 유소년 | 194 | 3480 |
| 엘리트 | 91 | 550 |
| 동호회 | 120 | 521 |
| 3x3 | 78 | 306 |

**집계 기준**

- 채널 판별: ① `games.scoresheet_memo`에 남은 자동발굴 채널명 ② `campaign_video_queue.json`의 `channel` ③ 나머지는 YouTube 공개 oEmbed로 영상별 채널명·채널 URL 조회. 채널 URL은 전부 oEmbed가 돌려준 공식 주소다.
- `games` 테이블에는 `source` 컬럼이 없어(`events.source`만 존재) 수집 경로는 `scoresheet_memo`로 구분했다. `broadcast_chapters_cache.json`은 저장소에 없어 사용하지 않았다.
- 영상 수는 유튜브 영상 ID 기준 중복 제거. 중계 통영상 1개에 여러 경기가 연결된 경우 영상 1개로 센다(DB 경기 수는 별도 열).
- 주력 종별은 DB `category`(대기열 파일은 `default_cat`) 기준 최다 그룹. 30% 이상인 두 번째 그룹은 `+`로 병기. **DB 종별 오분류(성인 디비전리그가 유소년 U12로 적재된 건 등, `docs/db_quality_audit_20261223.md` 2장)가 그대로 반영되므로** 동호회 중심 채널에 U12가 일부 섞여 보일 수 있다.
- 대기열 파일의 배구·족구 등 타 종목 영상 25건은 제외했다.

## 2. 채널 전체 표 (수집 영상 많은 순)

| # | 채널명 | 채널 주소 | 주력 종별 | 세부 종별(영상 수) | 수집 영상 | DB 영상 | DB 경기 | 대기열 전용 | 비고 |
|---:|---|---|---|---|---:|---:|---:|---:|---|
| 1 | 농구연구소 B-LAB | https://www.youtube.com/@basket-lab | 유소년 | 동호회 271, U12 266, U10 100, U15 94 | 947 | 858 | 862 | 89 |  |
| 2 | [BDR]동아리농구방 | https://www.youtube.com/@BDRBASKET | 유소년 + 동호회 | 동호회 300, U12 152, U11 77, U10 40 | 630 | 618 | 621 | 12 |  |
| 3 | KBA Live | https://www.youtube.com/@kbalive1925 | 유소년 | U12 86, U15 46, U10 23, 동호회 23 | 241 | 203 | 865 | 38 |  |
| 4 | 한국중고농구연맹 \| KSSBF | https://www.youtube.com/@KSSBF_TV | 엘리트 | 중등부 79, 고등부 78, 초등부 9, 동호회 1 | 167 | 120 | 567 | 47 |  |
| 5 | 울산농구인의 방 | https://www.youtube.com/@울산농구동호인들의방 | 동호회 + 유소년 | 동호회 83, U12 43, U10 7, 고등부 6 | 144 | 144 | 144 | 0 |  |
| 6 | 이준희 | https://www.youtube.com/@middleschoolbasketball | 유소년 + 3x3 | 3x3 48, U15 46, U12 13, 중등부 12 | 128 | 99 | 99 | 29 |  |
| 7 | KUSF SPORT | https://www.youtube.com/@KUSFSPORT_TV | 엘리트 | 대학부 99, 고등부 2, 3x3 1 | 102 | 65 | 65 | 37 |  |
| 8 | iTOP21sports | https://www.youtube.com/@iTOP21sports | 유소년 + 3x3 | 3x3 31, U12 22, U15 15, U11 11 | 99 | 84 | 84 | 15 |  |
| 9 | 득점왕TV  김포SK 검단 엘리트 농구교실 | https://www.youtube.com/@TV-qy9mv | 유소년 + 동호회 | U12 45, 동호회 29, U11 4, U14 4 | 88 | 87 | 87 | 1 |  |
| 10 | 아이레코드 | https://www.youtube.com/@아이레코드 | 유소년 | U12 27, U10 14, U15 13, U9 3 | 61 | 61 | 61 | 0 |  |
| 11 | 한국초등농구연맹 | https://www.youtube.com/@한국초등농구연맹 | 엘리트 | 초등부 45, U12 5, U10 4, 동호회 2 | 56 | 33 | 34 | 23 |  |
| 12 | HoopBeats | https://www.youtube.com/@HoopBeatsTV | 유소년 | U12 29, U11 9, U10 8, 3x3 6 | 52 | 52 | 52 | 0 |  |
| 13 | 팀파이브바스켓볼TV | https://www.youtube.com/@TV-mq1se | 유소년 | U15 21, U12 8, U11 5, 동호회 4 | 46 | 41 | 41 | 5 |  |
| 14 | 정관장 x 양주 키움 농구교실 | https://www.youtube.com/@양주키움농구교실 | 유소년 | U12 19, U11 9, 3x3 6, 동호회 5 | 43 | 43 | 44 | 0 |  |
| 15 | 의정부시농구협회 | https://www.youtube.com/@의정부시농구협회 | 유소년 + 동호회 | 동호회 15, U15 9, U12 8, U14 8 | 41 | 40 | 40 | 1 |  |
| 16 | 경기도농구협회 | https://www.youtube.com/@GGD_BASKET | 엘리트 | 고등부 17, 중등부 15, 초등부 4, 동호회 2 | 39 | 30 | 30 | 9 |  |
| 17 | Team KCK | https://www.youtube.com/@Team_kck | 유소년 | U12 33, 동호회 5 | 38 | 38 | 38 | 0 |  |
| 18 | tony Lee | https://www.youtube.com/@JUNWOOLEE515 | 유소년 | U15 16, U12 13, 동호회 4, 고등부 3 | 38 | 38 | 38 | 0 |  |
| 19 | 농구찐 | https://www.youtube.com/@행복바이러스-n2y | 유소년 | U13 20, U12 14, U11 2, U15 1 | 37 | 37 | 37 | 0 |  |
| 20 | 루틴 | https://www.youtube.com/@Routine91 | 유소년 | U10 17, U11 9, U12 4, 3x3 4 | 36 | 10 | 10 | 26 |  |
| 21 | 찬호의농구 | https://www.youtube.com/@찬호의농구 | 유소년 | U15 20, U12 7, 3x3 4, U14 2 | 34 | 33 | 33 | 1 |  |
| 22 | 구리리얼농구교실 | https://www.youtube.com/@구리리얼농구교실 | 유소년 | U15 23, U12 10 | 33 | 33 | 33 | 0 |  |
| 23 | 송파창스 | https://www.youtube.com/@songpachangs | 유소년 | U12 29, 동호회 4 | 33 | 33 | 33 | 0 |  |
| 24 | 농구랑놀자 | https://www.youtube.com/@농구랑놀자 | 유소년 + 엘리트 | U12 15, 초등부 14, U15 2, 고등부 1 | 32 | 32 | 32 | 0 |  |
| 25 | 농구선수 이하랑 | https://www.youtube.com/@hr_215 | 유소년 | U12 18, U10 9, U11 3 | 30 | 30 | 30 | 0 |  |
| 26 | 울산엠아이디농구단 | https://www.youtube.com/@ulsanmid | 3x3 + 유소년 | 3x3 13, U12 5, 동호회 4, 초등부 2 | 29 | 5 | 8 | 24 |  |
| 27 | 서울특별시 농구협회 | https://www.youtube.com/@서울특별시농구협-y5b | 유소년 | U12 19, 동호회 3, U10 1, U11 1 | 27 | 9 | 9 | 18 |  |
| 28 | KBA Live2 | https://www.youtube.com/@i-league6904 | 유소년 | U15 10, U12 10, U10 6, U8 1 | 27 | 26 | 174 | 1 |  |
| 29 | S&K U-12 | https://www.youtube.com/@핍쪼 | 유소년 | U12 24, U11 1 | 25 | 25 | 25 | 0 |  |
| 30 | 김포sk DY엘리트농구 | https://www.youtube.com/@gmcty321 | 유소년 | U12 16, U11 5, U15 2, 3x3 1 | 25 | 25 | 25 | 0 |  |
| 31 | 한국휠체어농구연맹 TV | https://www.youtube.com/@kwbl9959 | 동호회 | 동호회 24 | 24 | 24 | 24 | 0 |  |
| 32 | Team6 Basketball 팀식스 중3 | https://www.youtube.com/@team6basketball595 | 유소년 | U12 10, U15 4, 3x3 4, U11 3 | 23 | 19 | 19 | 4 |  |
| 33 | 전주스포츠클럽농구팀 | https://www.youtube.com/@전주스포츠클럽농구팀 | 유소년 | U12 11, U15 8, 중등부 1 | 20 | 20 | 20 | 0 |  |
| 34 | 우아래형제 | https://www.youtube.com/@우아래형제 | 유소년 | U12 11, U11 7, U10 2 | 20 | 20 | 20 | 0 |  |
| 35 | 🏀아아농TV🏀 | https://www.youtube.com/@TV-lm7oq | 동호회 | 동호회 15, 고등부 3, 초등부 2 | 20 | 18 | 18 | 2 |  |
| 36 | SNP 네트워크 | https://www.youtube.com/@snp4037 | 동호회 | 동호회 19, U12 1 | 20 | 19 | 19 | 1 |  |
| 37 | JIHOO.NO5 | https://www.youtube.com/@JIHOO.NO5 | 유소년 | U12 14, 동호회 2, U13 2 | 18 | 18 | 18 | 0 |  |
| 38 | 충남대학교 백마리그 농구 사무국 | https://www.youtube.com/@백마리그농구사무국 | 엘리트 | 대학부 18 | 18 | 18 | 18 | 0 |  |
| 39 | PMGSPORTS | https://www.youtube.com/@tvpmgsports | 동호회 | 동호회 18 | 18 | 18 | 18 | 0 |  |
| 40 | KBL TV | https://www.youtube.com/@onkbl | 유소년 | U14 6, U11 3, U10 3, U12 2 | 17 | 12 | 12 | 5 |  |
| 41 | 트웰브미디어 | https://www.youtube.com/@twelvemedia | 유소년 | U12 11, 3x3 5, U15 1 | 17 | 5 | 5 | 12 |  |
| 42 | 안양과천교육지원청 | https://www.youtube.com/@안양과천교육지원청 | 동호회 | 동호회 17 | 17 | 17 | 17 | 0 |  |
| 43 | jjong | https://www.youtube.com/@saylove1130 | 유소년 | U12 14, 3x3 2 | 16 | 16 | 16 | 0 |  |
| 44 | 겜돌리 | https://www.youtube.com/@겜돌리-e4q | 유소년 | U12 7, U13 4, U11 4, U10 1 | 16 | 15 | 15 | 1 |  |
| 45 | 전주JJ SPORTS | https://www.youtube.com/@전주JJ | 유소년 | U12 9, U11 4, U10 3 | 16 | 16 | 16 | 0 |  |
| 46 | 더그릿 라이브방송(u12,고등부) | https://www.youtube.com/@김병필-n1s | 유소년 | U11 6, U15 4, U12 4, U9 2 | 16 | 13 | 13 | 3 |  |
| 47 | No.9 방인영 | https://www.youtube.com/@B.I.Y9 | 유소년 | U12 16 | 16 | 16 | 16 | 0 |  |
| 48 | Daegu Basketball Association | https://www.youtube.com/@DaeguBasketballAssociation | 동호회 | 동호회 12, U12 3 | 15 | 15 | 15 | 0 |  |
| 49 | 펜앤마이크TV | https://www.youtube.com/@penn1TV | 유소년 | U12 9, U11 5 | 14 | 14 | 14 | 0 | 범용 방송 채널 |
| 50 | HSD DUNK Youtube | https://www.youtube.com/@hsddunkyoutube9708 | 엘리트 | 초등부 5, 고등부 3, 중등부 3, 3x3 2 | 13 | 5 | 5 | 8 |  |
| 51 | 해찬농구 | https://www.youtube.com/@해찬농구 | 3x3 | 3x3 12, 고등부 1 | 13 | 13 | 13 | 0 |  |
| 52 | 인남해스포츠 | https://www.youtube.com/@인남해스포츠 | 유소년 | U12 13 | 13 | 13 | 13 | 0 |  |
| 53 | 후아유 | https://www.youtube.com/@후아유2865 | 유소년 | U10 12 | 12 | 12 | 12 | 0 |  |
| 54 | OGEUM | https://www.youtube.com/@ssipsagi_duo | 3x3 | 3x3 12 | 12 | 12 | 12 | 0 |  |
| 55 | 중구농구협회 | https://www.youtube.com/@중구농구협회 | 동호회 | 동호회 12 | 12 | 12 | 12 | 0 |  |
| 56 | 한국대학농구연맹 | https://www.youtube.com/@kubf1964 | 엘리트 | 대학부 12 | 12 | 0 | 0 | 12 |  |
| 57 | 김태형 | https://www.youtube.com/@김태형-l4g4l | 3x3 | 3x3 8, U12 2, 동호회 1 | 11 | 5 | 5 | 6 |  |
| 58 | 아기와나 | https://www.youtube.com/@아기와나-no.1 | 3x3 + 동호회 | 3x3 6, 동호회 4, U12 1 | 11 | 10 | 10 | 1 |  |
| 59 | A Sports Story | https://www.youtube.com/@asportsstory | 동호회 | 동호회 11 | 11 | 10 | 10 | 1 |  |
| 60 | Team6 Basketball 팀식스 농구 중1 | https://www.youtube.com/@team6basketball3 | 유소년 | U11 8, U12 3 | 11 | 7 | 7 | 4 |  |
| 61 | 김도윤 농구영상🏀 | https://www.youtube.com/@김도윤-t7x-w3t | 유소년 + 동호회 | 동호회 4, 3x3 3, U11 2, U12 2 | 11 | 11 | 11 | 0 |  |
| 62 | 대한장애인농구협회 | https://www.youtube.com/@kwbf-official | 동호회 | 동호회 8, U12 2 | 10 | 9 | 9 | 1 |  |
| 63 | 아산 우리 U12대표팀 | https://www.youtube.com/@지형농구기록 | 유소년 | U12 8, U11 1, U10 1 | 10 | 10 | 10 | 0 |  |
| 64 | PianoGroovesBass | https://www.youtube.com/@손민우-m8o | 유소년 | U12 10 | 10 | 10 | 10 | 0 |  |
| 65 | 우아한스포츠 | https://www.youtube.com/@우아한스포츠 | 유소년 | U12 9, U15 1 | 10 | 10 | 10 | 0 |  |
| 66 | 드드드 | https://www.youtube.com/@드드드-y8k | 3x3 | 3x3 10 | 10 | 9 | 9 | 1 |  |
| 67 | 농구기록장 | https://www.youtube.com/@s_yoonje | 유소년 | U12 10 | 10 | 10 | 10 | 0 |  |
| 68 | NSB 농심카페 3X3 농구 대회 | https://www.youtube.com/@3X3NSB | 3x3 + 유소년 | 3x3 4, U15 3, 고등부 2 | 9 | 8 | 8 | 1 |  |
| 69 | 김은석 | https://www.youtube.com/@ygseo99 | 유소년 | U10 5, U12 2, U11 1, U9 1 | 9 | 9 | 9 | 0 |  |
| 70 | Son of basketball | https://www.youtube.com/@sonofbasketball | 유소년 + 엘리트 | U12 6, 초등부 1, 고등부 1, 중등부 1 | 9 | 9 | 9 | 0 |  |
| 71 | 매거진농구인생 | https://www.youtube.com/@basketball-life | 동호회 | 동호회 6, 3x3 2, 고등부 1 | 9 | 9 | 9 | 0 |  |
| 72 | 황우빈-YouTube | https://www.youtube.com/@황우빈-YouTube | 3x3 | 3x3 7, 고등부 2 | 9 | 8 | 8 | 1 |  |
| 73 | 농구왕 브이로그 | https://www.youtube.com/@daechi_08_basketball | 3x3 | 3x3 9 | 9 | 5 | 5 | 4 |  |
| 74 | Kuanmagic TV | https://www.youtube.com/@kuanmagictv | 유소년 + 동호회 | 동호회 3, 고등부 2, U12 2, U14 1 | 9 | 8 | 8 | 1 |  |
| 75 | 상록장복 | https://www.youtube.com/@snhappychange | 동호회 | 동호회 9 | 9 | 9 | 9 | 0 |  |
| 76 | 제주제일고등학교 청룡컵 | https://www.youtube.com/@jeil_hs.1955 | 동호회 | 동호회 9 | 9 | 9 | 9 | 0 |  |
| 77 | 대전 허수판독기 | https://www.youtube.com/@대전허수판독기 | 3x3 | 3x3 9 | 9 | 0 | 0 | 9 |  |
| 78 | 코바티비 | https://www.youtube.com/@kobatv1925 | 3x3 | 3x3 7, 동호회 2 | 9 | 0 | 0 | 9 |  |
| 79 | 소도서관 | https://www.youtube.com/@kjh33718 | 유소년 | U12 7, U11 1 | 8 | 8 | 8 | 0 |  |
| 80 | TRΞECODE | https://www.youtube.com/@treecode | 유소년 | U11 8 | 8 | 8 | 8 | 0 |  |
| 81 | 경북항공고등학교 농구부 | https://www.youtube.com/@경북항공고농구부 | 3x3 | 3x3 8 | 8 | 2 | 2 | 6 |  |
| 82 | 울산종합일보UJ&TV | https://www.youtube.com/@ujnews7678 | 3x3 + 유소년 | 3x3 4, U11 2, U12 1, 초등부 1 | 8 | 1 | 1 | 7 | 범용 방송 채널 |
| 83 | 히로 | https://www.youtube.com/@사용자-g2s | 3x3 | 3x3 5, U12 2 | 7 | 7 | 7 | 0 |  |
| 84 | 농구인생 게임저장소 | https://www.youtube.com/@농구인생게임저장소 | 엘리트 + 3x3 | 고등부 3, 3x3 3, 동호회 1 | 7 | 7 | 7 | 0 |  |
| 85 | MBC Sports+ | https://www.youtube.com/@MBCsportsplus | 엘리트 | 대학부 6, 중등부 1 | 7 | 2 | 2 | 5 | 범용 방송 채널 |
| 86 | 사랑스포츠 | https://www.youtube.com/@sarangsports | 유소년 | U15 4, U8 2, U10 1 | 7 | 5 | 5 | 2 |  |
| 87 | 부산농구TV | https://www.youtube.com/@TV-ip9gb | 동호회 | 동호회 7 | 7 | 6 | 6 | 1 |  |
| 88 | riccone choi | https://www.youtube.com/@hyepooh | 유소년 | U12 6, U9 1 | 7 | 7 | 7 | 0 |  |
| 89 | 승우승현 | https://www.youtube.com/@모모샤넬 | 유소년 | U12 6, 동호회 1 | 7 | 7 | 7 | 0 |  |
| 90 | 지완농구 | https://www.youtube.com/@jivvanx | 3x3 | 3x3 7 | 7 | 7 | 7 | 0 |  |
| 91 | eunsoulmate🎨🏀 | https://www.youtube.com/@eunsoulmate | 유소년 | U12 5, U13 1, 동호회 1 | 7 | 7 | 7 | 0 |  |
| 92 | 비법전수 | https://www.youtube.com/@비법전수 | 동호회 | 동호회 6, U12 1 | 7 | 0 | 0 | 7 |  |
| 93 | 부산광역시농구협회 | https://www.youtube.com/@busanbasketball | 동호회 | 동호회 6, 3x3 1 | 7 | 0 | 0 | 7 |  |
| 94 | SuperTeammo | https://www.youtube.com/@SuperTeammo | 동호회 + 유소년 | 동호회 3, U12 3 | 6 | 6 | 6 | 0 |  |
| 95 | 김정년 테크니컬킴 | https://www.youtube.com/@김정년테크니컬킴 | 3x3 | 3x3 6 | 6 | 1 | 1 | 5 |  |
| 96 | 후현하_농라벨🏀 | https://www.youtube.com/@kjej0906 | 유소년 + 동호회 | U12 3, 동호회 3 | 6 | 6 | 6 | 0 |  |
| 97 | 팅커벨 | https://www.youtube.com/@팅커벨-e1b | 3x3 + 엘리트 | 3x3 4, 초등부 2 | 6 | 5 | 5 | 1 |  |
| 98 | 아산 삼성썬더스 U12 대표팀 | (URL 미확보) | 유소년 | U12 5, U10 1 | 6 | 5 | 5 | 1 |  |
| 99 | 대한지적장애인농구협회 | https://www.youtube.com/@대한지적장애인농구협 | 동호회 | 동호회 6 | 6 | 6 | 6 | 0 |  |
| 100 | MZR_official | https://www.youtube.com/@Ajou_MZR | 3x3 | 3x3 6 | 6 | 6 | 6 | 0 |  |
| 101 | 용인KT소닉붐주니어 | https://www.youtube.com/@ktpec8150 | 3x3 | 3x3 4, 동호회 1, 고등부 1 | 6 | 5 | 5 | 1 |  |
| 102 | 전주시농구협회 | https://www.youtube.com/@전주시농구협회 | 동호회 | 동호회 6 | 6 | 6 | 6 | 0 |  |
| 103 | 우유아빠 농구 | https://www.youtube.com/@김수민-i7f5n | 유소년 | U12 6 | 6 | 6 | 6 | 0 |  |
| 104 | 정영화 | https://www.youtube.com/@yh_movie | 유소년 | U12 5, 중등부 1 | 6 | 5 | 5 | 1 |  |
| 105 | 축구신동하TV x RUHA Basketball | https://www.youtube.com/@donghasoccer | 유소년 + 동호회 | U12 4, 동호회 2 | 6 | 6 | 6 | 0 |  |
| 106 | 전주호성중학교 농구 및 축구부 | https://www.youtube.com/@전주호성중_농구부 | 유소년 | U15 6 | 6 | 6 | 6 | 0 |  |
| 107 | 염딱의 농구일기 | https://www.youtube.com/@염딱의농구일기 | 동호회 | 동호회 6 | 6 | 6 | 6 | 0 |  |
| 108 | 유준용 | https://www.youtube.com/@유준용-i2k | 유소년 | U15 5, U12 1 | 6 | 1 | 1 | 5 |  |
| 109 | 이시현 | https://www.youtube.com/@user-lshbasketball | 3x3 | 3x3 6 | 6 | 1 | 1 | 5 |  |
| 110 | JWAN HOOPS | https://www.youtube.com/@jiwanhoops | 유소년 | U10 5, U12 1 | 6 | 0 | 0 | 6 |  |
| 111 | SPORTS BQ | https://www.youtube.com/@SPORTSBQ | 유소년 | U10 6 | 6 | 0 | 0 | 6 |  |
| 112 | KWANGHOON CHANG | https://www.youtube.com/@KWANGHOONCHANG-e4v | 3x3 | 3x3 6 | 6 | 0 | 0 | 6 |  |
| 113 | 농농TV | https://www.youtube.com/@choikunman | 엘리트 | 초등부 4, U10 1 | 5 | 2 | 2 | 3 |  |
| 114 | 전설의마선생 | https://www.youtube.com/@LegendaryMasterma | 유소년 | U12 4, 동호회 1 | 5 | 5 | 5 | 0 |  |
| 115 | (방가샷bangga_shoot) | https://www.youtube.com/@user-bangga_shoot | 3x3 | 3x3 5 | 5 | 5 | 5 | 0 |  |
| 116 | 백곰 is | https://www.youtube.com/@lsb415 | 유소년 | U12 5 | 5 | 5 | 5 | 0 |  |
| 117 | KXO 3x3 | https://www.youtube.com/@kxo3x346 | 3x3 | 3x3 4, U12 1 | 5 | 5 | 5 | 0 |  |
| 118 | 김태용 | https://www.youtube.com/@ktyky22 | 유소년 | U11 3, U12 2 | 5 | 4 | 4 | 1 |  |
| 119 | BEAT MONSTER | https://www.youtube.com/@beatmonster22 | 유소년 | U15 3, U12 1, U11 1 | 5 | 5 | 5 | 0 |  |
| 120 | 안산TOP basketball | https://www.youtube.com/@안산TOPbasketball | 유소년 | U15 5 | 5 | 5 | 5 | 0 |  |
| 121 | 농구영상집 | https://www.youtube.com/@농구영상집 | 엘리트 + 유소년 | 고등부 3, U12 2 | 5 | 5 | 5 | 0 |  |
| 122 | Yenooh | https://www.youtube.com/@Yenooh | 유소년 | U12 3, U11 1, 동호회 1 | 5 | 5 | 5 | 0 |  |
| 123 | Again | https://www.youtube.com/@GEOCHANG_BASKETBALL | 유소년 | U12 4, 고등부 1 | 5 | 5 | 5 | 0 |  |
| 124 | SK_Turningpoint Basketball | https://www.youtube.com/@SKTPBB | 동호회 + 엘리트 | 동호회 2, 초등부 2, U15 1 | 5 | 4 | 4 | 1 |  |
| 125 | 뽈인러브 | https://www.youtube.com/@bball_in_love | 엘리트 + 3x3 | 3x3 2, 초등부 1, 중등부 1, 고등부 1 | 5 | 2 | 2 | 3 |  |
| 126 | 김용수 | https://www.youtube.com/@김용수-q2j | 유소년 | U11 5 | 5 | 5 | 5 | 0 |  |
| 127 | 달서구농구협회 | https://www.youtube.com/@달서구농구협회-c4p | 동호회 | 동호회 5 | 5 | 5 | 5 | 0 |  |
| 128 | 클러치타임스포츠 | https://www.youtube.com/@클러치타임스포츠 | 유소년 | U14 2, U15 1, U12 1, U13 1 | 5 | 5 | 5 | 0 |  |
| 129 | Jh Lim | https://www.youtube.com/@jhlim9015 | 유소년 | U10 4, U12 1 | 5 | 5 | 5 | 0 |  |
| 130 | 공주대학교 ABC | https://www.youtube.com/@ABC-ee7py | 엘리트 | 대학부 5 | 5 | 5 | 5 | 0 |  |
| 131 | No.5 오주원 | https://www.youtube.com/@No.5오주원 | 유소년 | U12 5 | 5 | 5 | 5 | 0 |  |
| 132 | 김포소노농구티비 | https://www.youtube.com/@김포소노농구티비 | 유소년 | U15 5 | 5 | 5 | 5 | 0 |  |
| 133 | 성민 | https://www.youtube.com/@성민-q1s | 3x3 | 3x3 5 | 5 | 0 | 0 | 5 |  |
| 134 | 최진산 | https://www.youtube.com/@acecjs00 | 3x3 | 3x3 5 | 5 | 0 | 0 | 5 |  |
| 135 | SUOH_55 | https://www.youtube.com/@no.fiftyfive | 유소년 | U13 2, U12 2 | 4 | 4 | 4 | 0 |  |
| 136 | PHE | https://www.youtube.com/@phe865 | 3x3 | 3x3 3, 동호회 1 | 4 | 4 | 4 | 0 |  |
| 137 | 박하람🏀 | (URL 미확보) | 유소년 | U12 4 | 4 | 4 | 4 | 0 |  |
| 138 | 시립성북청소년센터 | https://www.youtube.com/@seongbukyouthcenter | 3x3 | 3x3 2, 중등부 1, U15 1 | 4 | 4 | 4 | 0 |  |
| 139 | 이윤석그는감히전설이라고할수있나? | https://www.youtube.com/@yuxnsk.e | 3x3 | 3x3 4 | 4 | 4 | 4 | 0 |  |
| 140 | 시흥 리틀 썬더스 U12 | (URL 미확보) | 유소년 | U12 4 | 4 | 3 | 3 | 1 |  |
| 141 | kwonda | https://www.youtube.com/@lklklk2410 | 유소년 | U9 4 | 4 | 4 | 4 | 0 |  |
| 142 | 최승브로 | https://www.youtube.com/@ilixzxili | 엘리트 | 초등부 3, U9 1 | 4 | 4 | 4 | 0 |  |
| 143 | YOON | https://www.youtube.com/@GTO_Yoon | 유소년 + 엘리트 | U12 2, 고등부 2 | 4 | 4 | 4 | 0 |  |
| 144 | 어쩌다농구맘 | https://www.youtube.com/@어쩌다다둥맘syj | 유소년 | 고등부 1, U10 1, 동호회 1, U15 1 | 4 | 4 | 4 | 0 |  |
| 145 | 광양 에어 | https://www.youtube.com/@GY_Air | 동호회 | 동호회 4 | 4 | 3 | 3 | 1 |  |
| 146 | fivetrue | https://www.youtube.com/@fivetrue3129 | 엘리트 | 초등부 2, U12 1, 3x3 1 | 4 | 2 | 2 | 2 |  |
| 147 | 전진환 | https://www.youtube.com/@basket-ball-f1k | 유소년 | U10 3, U12 1 | 4 | 4 | 4 | 0 |  |
| 148 | 전남아이들 | https://www.youtube.com/@전남아이들 | 3x3 | 3x3 4 | 4 | 4 | 4 | 0 |  |
| 149 | 박준명 | https://www.youtube.com/@박준명-o4f | 동호회 | 동호회 4 | 4 | 4 | 4 | 0 |  |
| 150 | 천호진 | https://www.youtube.com/@hwashin83 | 유소년 | U12 4 | 4 | 4 | 4 | 0 |  |
| 151 | 슈팅핏, 스포츠의 즐거움 | https://www.youtube.com/@shootingfit | 동호회 | 동호회 4 | 4 | 4 | 4 | 0 |  |
| 152 | Coach Yoon | https://www.youtube.com/@coachyoonno9 | 동호회 + 유소년 | 동호회 2, U15 2 | 4 | 4 | 4 | 0 |  |
| 153 | 래용 | https://www.youtube.com/@RAEYONG | 유소년 | U12 4 | 4 | 4 | 4 | 0 |  |
| 154 | 퍼스트농구교실 | https://www.youtube.com/@퍼스트농구교실 | 동호회 | 동호회 3, U10 1 | 4 | 4 | 4 | 0 |  |
| 155 | 한기범농구교실(Hankibum's Basketball) | https://www.youtube.com/@hankibumbasketball | 유소년 | U12 4 | 4 | 4 | 4 | 0 |  |
| 156 | basket_clutchs | https://www.youtube.com/@basket_clutchs | 유소년 | U12 4 | 4 | 4 | 4 | 0 |  |
| 157 | 가래떡누나 | https://www.youtube.com/@가래떡누나 | 유소년 + 엘리트 | U15 2, 중등부 2 | 4 | 0 | 0 | 4 |  |
| 158 | 배홍규 | https://www.youtube.com/@배홍규-p3d | 유소년 | U15 3, 동호회 1 | 4 | 0 | 0 | 4 |  |
| 159 | Gimpo Hoopstar | https://www.youtube.com/@GimpoHoopstar | 유소년 | U12 3 | 3 | 3 | 3 | 0 |  |
| 160 | 리얼농구교실 | https://www.youtube.com/@리얼농구교실 | 유소년 | U12 2, U10 1 | 3 | 2 | 2 | 1 |  |
| 161 | spkt | https://www.youtube.com/@jby1sport | 유소년 | U12 3 | 3 | 3 | 3 | 0 |  |
| 162 | lunexor | https://www.youtube.com/@lunexor-o2g | 3x3 | 3x3 3 | 3 | 3 | 3 | 0 |  |
| 163 | JYPBT | https://www.youtube.com/@JYPBT | 동호회 + 엘리트 | 동호회 2, 고등부 1 | 3 | 2 | 2 | 1 |  |
| 164 | 올스 | (URL 미확보) | 동호회 + 엘리트 | 동호회 2, 고등부 1 | 3 | 1 | 1 | 2 |  |
| 165 | TV야농 | https://www.youtube.com/@TV-jq4yw | 동호회 | 동호회 3 | 3 | 2 | 2 | 1 |  |
| 166 | DIT농구 | https://www.youtube.com/@DIT농구 | 유소년 | U12 3 | 3 | 3 | 3 | 0 |  |
| 167 | HIM COACH 50 | https://www.youtube.com/@HIMCOACH50 | 3x3 | 3x3 3 | 3 | 2 | 2 | 1 |  |
| 168 | 고구마tv | https://www.youtube.com/@story8514 | 유소년 | U12 3 | 3 | 1 | 1 | 2 |  |
| 169 | JUMPBALL | https://www.youtube.com/@Korea_No.1_Basketball_Magazine | 3x3 + 엘리트 | 3x3 2, 고등부 1 | 3 | 1 | 1 | 2 |  |
| 170 | 세명고농구부 | https://www.youtube.com/@하정혁아니다 | 엘리트 + 동호회 + 3x3 | 고등부 1, 동호회 1, 3x3 1 | 3 | 3 | 3 | 0 |  |
| 171 | 이호중 파이널스 여자 농구부 | https://www.youtube.com/@iho_finals_basketball_team | 엘리트 | 중등부 2, 고등부 1 | 3 | 3 | 3 | 0 |  |
| 172 | 라이브온 미디어 | https://www.youtube.com/@liveonmedia01 | 유소년 | U10 3 | 3 | 3 | 3 | 0 |  |
| 173 | 장채원 | https://www.youtube.com/@장채원-b1k | 유소년 | U12 2, U11 1 | 3 | 3 | 3 | 0 |  |
| 174 | 하면하죠 | https://www.youtube.com/@하면하죠 | 엘리트 | 중등부 3 | 3 | 1 | 1 | 2 |  |
| 175 | 의띠 | https://www.youtube.com/@EUITTI | 동호회 + 3x3 | 동호회 2, 3x3 1 | 3 | 1 | 1 | 2 |  |
| 176 | 수민배 | https://www.youtube.com/@sminbaee | 동호회 + 엘리트 | 동호회 2, 고등부 1 | 3 | 3 | 3 | 0 |  |
| 177 | P.E. TIME! 체육시간 | https://www.youtube.com/@p.e.time-7731 | 엘리트 | 고등부 3 | 3 | 3 | 3 | 0 |  |
| 178 | 농구는 심장으로 (NSB 농심카페) 배우람 | https://www.youtube.com/@NSB23 | 3x3 | 3x3 3 | 3 | 3 | 3 | 0 |  |
| 179 | 동현쌤 | https://www.youtube.com/@동현티쳐 | 동호회 + 유소년 | 동호회 2, U12 1 | 3 | 3 | 3 | 0 |  |
| 180 | 울산대 기린배 농구대회 | https://www.youtube.com/@uoubasketkirin | 엘리트 | 고등부 3 | 3 | 2 | 2 | 1 |  |
| 181 | 현대모비스 농구동호회 | https://www.youtube.com/@AUTOMONS | 동호회 | 동호회 3 | 3 | 3 | 3 | 0 |  |
| 182 | 학교체육진흥회 | https://www.youtube.com/@cspeptv | 엘리트 + 동호회 | 동호회 1, 초등부 1, 고등부 1 | 3 | 1 | 1 | 2 |  |
| 183 | 고창고등학교 | https://www.youtube.com/@고창고등학교 | 유소년 | U12 3 | 3 | 3 | 3 | 0 |  |
| 184 | JBS 장검중학교 방송부 | https://www.youtube.com/@JBS_LONGSWORD | 유소년 | U15 3 | 3 | 3 | 3 | 0 |  |
| 185 | 환상의 케미 | https://www.youtube.com/@mrkemi99 | 유소년 + 동호회 | U12 2, 동호회 1 | 3 | 3 | 3 | 0 |  |
| 186 | 쓰리에스 | https://www.youtube.com/@농구삼형제 | 유소년 + 3x3 | 3x3 1, U15 1, U13 1 | 3 | 3 | 3 | 0 |  |
| 187 | 김정호 | https://www.youtube.com/@김정호-k4m | 유소년 | U12 3 | 3 | 3 | 3 | 0 |  |
| 188 | FIBA3x3 - The 3x3 Basketball Channel | https://www.youtube.com/@FIBA3x3 | 3x3 | 3x3 3 | 3 | 1 | 1 | 2 |  |
| 189 | Mr. Kyle So | https://www.youtube.com/@mr.kyleso2688 | 유소년 | U10 3 | 3 | 0 | 0 | 3 |  |
| 190 | 윤선수🏀 | https://www.youtube.com/@player_yoon07 | 3x3 | 3x3 3 | 3 | 0 | 0 | 3 |  |
| 191 | 백호TV | https://www.youtube.com/@hbc6096 | 3x3 | 3x3 3 | 3 | 0 | 0 | 3 |  |
| 192 | 동탄 LG SAKERS 09 | https://www.youtube.com/@동탄LGSAKERS09 | 3x3 | 3x3 3 | 3 | 0 | 0 | 3 |  |
| 193 | The K농구리그 | https://www.youtube.com/@Thek_basketball | 엘리트 | 초등부 3 | 3 | 0 | 0 | 3 |  |
| 194 | 스탐 | https://www.youtube.com/@mbcsports01 | 엘리트 | 대학부 3 | 3 | 0 | 0 | 3 |  |
| 195 | AM아마추어매니저 | https://www.youtube.com/@am8042 | 동호회 | 동호회 3 | 3 | 0 | 0 | 3 |  |
| 196 | 농구천재 | https://www.youtube.com/@whitecut2 | 3x3 | 3x3 3 | 3 | 0 | 0 | 3 |  |
| 197 | 강직진 | https://www.youtube.com/@강직진 | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 198 | 대전.세종 BB TEAM C'MON(커몬) | https://www.youtube.com/@COMMON_BB | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 199 | 축복의지팡이 | https://www.youtube.com/@불사신축복의지팡이 | 유소년 | U15 2 | 2 | 2 | 2 | 0 |  |
| 200 | 즐농일지 | https://www.youtube.com/@TheOrangedad | 3x3 | 3x3 2 | 2 | 2 | 2 | 0 |  |
| 201 | J&J | https://www.youtube.com/@튼튼한JnJ | 유소년 + 엘리트 | U12 1, 초등부 1 | 2 | 2 | 2 | 0 |  |
| 202 | TV부경농 | https://www.youtube.com/@TV-if6yx | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 203 | 멀티플72 | https://www.youtube.com/@멀티플72 | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 204 | JNG 경기 영상 | https://www.youtube.com/@JNG경기영상 | 유소년 | U12 2 | 2 | 2 | 2 | 0 |  |
| 205 | 울산대 농구부 | https://www.youtube.com/@울산대농구부 | 엘리트 | 대학부 2 | 2 | 1 | 1 | 1 |  |
| 206 | 김대환 | https://www.youtube.com/@김대환-n1z | 엘리트 | 중등부 2 | 2 | 2 | 2 | 0 |  |
| 207 | 현이 정이의 농구 저장소 | https://www.youtube.com/@빵권-jyk | 유소년 | U12 1, U10 1 | 2 | 2 | 2 | 0 |  |
| 208 | chan | https://www.youtube.com/@chanTV-l7w | 유소년 | U8 2 | 2 | 2 | 2 | 0 |  |
| 209 | MJ HOOPER | https://www.youtube.com/@chaemin8902 | 유소년 | U9 2 | 2 | 2 | 2 | 0 |  |
| 210 | 이선생 | https://www.youtube.com/@IRONMAN.LEEteacher | 엘리트 + 동호회 | 중등부 1, 동호회 1 | 2 | 2 | 2 | 0 |  |
| 211 | 곤지티비 | https://www.youtube.com/@곤지티비 | 동호회 | 동호회 2 | 2 | 1 | 1 | 1 |  |
| 212 | 농구알려주는남자_조효현 | https://www.youtube.com/@jokkang1811 | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 213 | bluesky의 채널 (bluesky) | https://www.youtube.com/@tiranium1 | 유소년 + 동호회 | U15 1, 동호회 1 | 2 | 2 | 2 | 0 |  |
| 214 | 삼성썬더스 파주운정점 | https://www.youtube.com/@파주썬더스 | 유소년 | U11 2 | 2 | 2 | 2 | 0 |  |
| 215 | 한준 | https://www.youtube.com/@한준-d9p | 유소년 | U11 1, U12 1 | 2 | 2 | 2 | 0 |  |
| 216 | 수원시농구협회 | https://www.youtube.com/@수원시농구협회 | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 217 | 이대훈 | https://www.youtube.com/@j123pd | 유소년 | U12 2 | 2 | 2 | 2 | 0 |  |
| 218 | KBS N SPORTS | https://www.youtube.com/@KBSNSPORTS_official | 3x3 + 엘리트 | 3x3 1, 고등부 1 | 2 | 1 | 1 | 1 | 범용 방송 채널 |
| 219 | pocheon_storm_basketball | https://www.youtube.com/@pocheon_storm_basketball | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 220 | 이백이(영튜브) | https://www.youtube.com/@이백이영튜브 | 동호회 + 3x3 | 동호회 1, 3x3 1 | 2 | 2 | 2 | 0 |  |
| 221 | 바스켓비터즈_Of_더그릿 | https://www.youtube.com/@basketbeater0505 | 유소년 | U10 2 | 2 | 2 | 2 | 0 |  |
| 222 | 시흥TOP2024 | https://www.youtube.com/@시흥TOP2024-m3m | 엘리트 + 유소년 | 중등부 1, U15 1 | 2 | 1 | 1 | 1 |  |
| 223 | 관산똘똘이 | https://www.youtube.com/@관산똘똘이-seongsa | 3x3 + 동호회 | 3x3 1, 동호회 1 | 2 | 2 | 2 | 0 |  |
| 224 | 전라중농구부 | https://www.youtube.com/@전라중농구부 | 유소년 | U12 2 | 2 | 2 | 2 | 0 |  |
| 225 | 포비스 스포츠 클럽 | https://www.youtube.com/@포비스스포츠클럽 | 유소년 | U12 2 | 2 | 2 | 2 | 0 |  |
| 226 | 양전짱 | https://www.youtube.com/@양전짱 | 3x3 | 3x3 2 | 2 | 1 | 1 | 1 |  |
| 227 | Kh | https://www.youtube.com/@kh3211 | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 228 | kwanghee lee | https://www.youtube.com/@kwangheelee4820 | 유소년 | U15 2 | 2 | 2 | 2 | 0 |  |
| 229 | RealBasketball | https://www.youtube.com/@real_basketball_jeju | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 230 | S&K U-14 | https://www.youtube.com/@태태기-e1e | 유소년 | U12 1, U11 1 | 2 | 2 | 2 | 0 |  |
| 231 | 리틀커리 하랑 [ Little Curry HARANG ] | https://www.youtube.com/@리틀커리하랑LittleCurryH | 유소년 + 동호회 | U11 1, 동호회 1 | 2 | 2 | 2 | 0 |  |
| 232 | kai basketball | https://www.youtube.com/@leedragon6543 | 유소년 | U11 1, U15 1 | 2 | 1 | 1 | 1 |  |
| 233 | W클럽티비 | https://www.youtube.com/@WKBL_GIRLS | 유소년 | U15 1, U12 1 | 2 | 2 | 2 | 0 |  |
| 234 | LALALULU1214 | https://www.youtube.com/@rmusashi37 | 유소년 | U15 1, U12 1 | 2 | 2 | 2 | 0 |  |
| 235 | 법조인 농구대회 | https://www.youtube.com/@lawmance2012 | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 236 | BINGOMAN | https://www.youtube.com/@bingoman123 | 유소년 | U12 2 | 2 | 2 | 2 | 0 |  |
| 237 | 플렉스체대입시 일산교육원 | https://www.youtube.com/@플렉스일산교육원 | 3x3 + 유소년 | 3x3 1, U12 1 | 2 | 2 | 2 | 0 |  |
| 238 | 번아웃농구팀 | https://www.youtube.com/@번아웃농구팀 | 동호회 | 동호회 2 | 2 | 2 | 2 | 0 |  |
| 239 | 바스켓퀵티비 | https://www.youtube.com/@bbquicktv | 유소년 + 엘리트 | U12 1, 대학부 1 | 2 | 2 | 2 | 0 |  |
| 240 | cotion61 | https://www.youtube.com/@cotion61 | 유소년 | U12 2 | 2 | 2 | 2 | 0 |  |
| 241 | 맨투맨후니 | https://www.youtube.com/@맨투맨후니-v1v | 엘리트 | 고등부 2 | 2 | 2 | 2 | 0 |  |
| 242 | 곽쌤스클 | https://www.youtube.com/@곽쌤스클 | 엘리트 | 초등부 2 | 2 | 2 | 2 | 0 |  |
| 243 | Underdog Club Basketball(Dad and Son) | https://www.youtube.com/@dadandson1668 | 유소년 | U12 2 | 2 | 2 | 2 | 0 |  |
| 244 | 여농티비 | https://www.youtube.com/@WKBL_official | 엘리트 | 고등부 2 | 2 | 0 | 0 | 2 |  |
| 245 | 송유근 | https://www.youtube.com/@송유근-v3j | 엘리트 + 동호회 | 고등부 1, 동호회 1 | 2 | 0 | 0 | 2 |  |
| 246 | 용(Mingy) SPORTS | https://www.youtube.com/@용MingySPORTS | 엘리트 | 대학부 2 | 2 | 0 | 0 | 2 |  |
| 247 | 고고볼링(GoGoBowling) | https://www.youtube.com/@gogobowling | 동호회 | 동호회 2 | 2 | 0 | 0 | 2 |  |
| 248 | SEUNG HA | https://www.youtube.com/@seungha-745 | 동호회 + 유소년 | 동호회 1, U15 1 | 2 | 0 | 0 | 2 |  |
| 249 | 서울특별시강동송파교육지원청 | https://www.youtube.com/@서울특별시강동송-d3n | 3x3 | 3x3 2 | 2 | 0 | 0 | 2 |  |
| 250 | 한스팸 | https://www.youtube.com/@한스팸-r6o | 동호회 + 유소년 | 동호회 1, U12 1 | 2 | 0 | 0 | 2 |  |
| 251 | TwO 윤이네 | https://www.youtube.com/@basket_man11 | 동호회 | 동호회 2 | 2 | 0 | 0 | 2 |  |
| 252 | WJ K | https://www.youtube.com/@wjk2 | 동호회 | 동호회 2 | 2 | 0 | 0 | 2 |  |
| 253 | 코스모스 | https://www.youtube.com/@코스코스모-exp24 | 동호회 | 동호회 2 | 2 | 0 | 0 | 2 |  |
| 254 | 루낌있다. | https://www.youtube.com/@루낌있다 | 엘리트 | 초등부 1 | 1 | 1 | 2 | 0 |  |
| 255 | 심심한사람 | https://www.youtube.com/@심심한사람-g5g | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 256 | 따코24 | https://www.youtube.com/@따코24 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 257 | 3X3 Cepheus | https://www.youtube.com/@3x3cepheus34 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 258 | KNHBA | https://www.youtube.com/@knhba | 엘리트 | 고등부 1 | 1 | 1 | 1 | 0 |  |
| 259 | TEAM PLAYER TV - 청주 플레이어 농구팀 | https://www.youtube.com/@cjplayertv | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 260 | AAB | https://www.youtube.com/@AAB_official_kr | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 261 | 한남대 농구부soul | https://www.youtube.com/@soul-nw3zc | 엘리트 | 대학부 1 | 1 | 1 | 1 | 0 |  |
| 262 | 등반여신 | https://www.youtube.com/@ice_climberlee | 엘리트 | 대학부 1 | 1 | 1 | 1 | 0 |  |
| 263 | 송승윤 | https://www.youtube.com/@송승윤-s5u | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 264 | Dreamshake | https://www.youtube.com/@dreamshake2392 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 265 | 벌키농구교실 | https://www.youtube.com/@벌키농구교실 | 엘리트 | 초등부 1 | 1 | 1 | 1 | 0 |  |
| 266 | 문종우 | https://www.youtube.com/@문종우-r8p | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 267 | 이현주 | https://www.youtube.com/@이현주-x5q3b | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 268 | 리바왕김리바 | https://www.youtube.com/@리바왕김리바 | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 269 | 구마GUMA | https://www.youtube.com/@GUMA-we3nt | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 270 | Jay Lee | https://www.youtube.com/@jaylee7635 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 271 | 이정철 | https://www.youtube.com/@이정철-h8r | 엘리트 | 고등부 1 | 1 | 1 | 1 | 0 |  |
| 272 | 서지승의 농구 다이어리 | https://www.youtube.com/@tombseo | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 273 | 최낙훈INACREW농구 | https://www.youtube.com/@inacrew6676 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 274 | 손끝감각 | https://www.youtube.com/@손끝감각 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 275 | 홍spirit | https://www.youtube.com/@spirit2363 | 유소년 | U10 1 | 1 | 1 | 1 | 0 |  |
| 276 | 전형준 | https://www.youtube.com/@slowbystiz7215 | 엘리트 | 초등부 1 | 1 | 1 | 1 | 0 |  |
| 277 | 와이디 | https://www.youtube.com/@와이디-h2i | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 278 | TeamOkay | https://www.youtube.com/@teamokay2892 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 279 | 이연우 | https://www.youtube.com/@y_xvro | 엘리트 | 고등부 1 | 1 | 1 | 1 | 0 |  |
| 280 | 하이피스포츠 | https://www.youtube.com/@high_p_sports | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 281 | 쏭킬런TV | https://www.youtube.com/@TV-ru2go | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 282 | 농구영상tv | https://www.youtube.com/@tv-bi2yc | 엘리트 | 초등부 1 | 1 | 1 | 1 | 0 |  |
| 283 | EHYUNG PARK | https://www.youtube.com/@ehyungpark1195 | 유소년 | U11 1 | 1 | 1 | 1 | 0 |  |
| 284 | 김봉준 | https://www.youtube.com/@bong__curry | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 285 | DsTV “시퓨” | https://www.youtube.com/@dstv9299 | 엘리트 | 초등부 1 | 1 | 1 | 1 | 0 |  |
| 286 | 석영 | https://www.youtube.com/@석영농구 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 287 | 한승호 | https://www.youtube.com/@kokoma_ho | 엘리트 | 고등부 1 | 1 | 1 | 1 | 0 |  |
| 288 | eju | https://www.youtube.com/@eju-r3p | 엘리트 | 고등부 1 | 1 | 1 | 1 | 0 |  |
| 289 | 문경곤 | https://www.youtube.com/@mkkon76 | 유소년 | U11 1 | 1 | 1 | 1 | 0 |  |
| 290 | 초이T | https://www.youtube.com/@최승현-c7e | 엘리트 | 초등부 1 | 1 | 1 | 1 | 0 |  |
| 291 | director_K | https://www.youtube.com/@김용-e4z | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 292 | joshua | https://www.youtube.com/@joshua-gv9qe | 유소년 | U11 1 | 1 | 1 | 1 | 0 |  |
| 293 | 일택어택 | https://www.youtube.com/@일택어택 | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 294 | 대한민국 농구중심 익산! | https://www.youtube.com/@allforone37 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 295 | 체육대장 | https://www.youtube.com/@체육대장 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 296 | 김동현 | https://www.youtube.com/@현-e6x2b | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 297 | 하청농구 욱병장 | https://www.youtube.com/@하청농구욱병장 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 298 | 애월아이둘 | https://www.youtube.com/@aewolidul | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 299 | 픽크롤 | https://www.youtube.com/@픽크롤 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 300 | 조진준 | https://www.youtube.com/@조진준-k6m | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 301 | 오이시예 | https://www.youtube.com/@오이시예1 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 302 | KCC 이지스 유소년 대표팀 스킬팩토리 주니어 | https://www.youtube.com/@skillfactoryjunior | 유소년 | U10 1 | 1 | 1 | 1 | 0 |  |
| 303 | 더그릿 Born in 2013 | https://www.youtube.com/@더그릿Bornin2013 | 유소년 | U10 1 | 1 | 1 | 1 | 0 |  |
| 304 | 쭈니비버 | https://www.youtube.com/@쭈니비버 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 305 | MINSIK's SENSE | https://www.youtube.com/@minsikssense2205 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 306 | 서울삼육고등학교 SEOUL SAHMYOOK(구리) | https://www.youtube.com/@seoul36hs | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 307 | ssam choding | https://www.youtube.com/@ssamchoding8451 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 308 | 스파이크워 | https://www.youtube.com/@SPIKEWAR_official | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 309 | 마이구미TV | https://www.youtube.com/@Mygumi_best | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 310 | 소소자매 아빠 | https://www.youtube.com/@소소자매아빠 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 311 | 김소희 | https://www.youtube.com/@김소희-i8z8c | 유소년 | U10 1 | 1 | 1 | 1 | 0 |  |
| 312 | 농친놈 에미^^;; | https://www.youtube.com/@정은주-c8f | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 313 | MOST pictures | https://www.youtube.com/@mopic_films | 엘리트 | 고등부 1 | 1 | 1 | 1 | 0 |  |
| 314 | 신엄중학교 방송부 | https://www.youtube.com/@신엄중학교방송부 | 엘리트 | 중등부 1 | 1 | 1 | 1 | 0 |  |
| 315 | seung hoon lee | https://www.youtube.com/@seunghoonlee84 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 316 | Ryan kang | https://www.youtube.com/@ryankang7858 | 유소년 | U10 1 | 1 | 1 | 1 | 0 |  |
| 317 | mom kim | https://www.youtube.com/@sjkim0514 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 318 | 사이다킴 | https://www.youtube.com/@cider1234 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 319 | 닥터 오비제이 DR OBJ | https://www.youtube.com/@drobj1197 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 320 | 슛돌이MJ | https://www.youtube.com/@MJ-xk7fz | 유소년 | U11 1 | 1 | 1 | 1 | 0 |  |
| 321 | 아삼썬 2015년생 (🏀No.12 챔's) | https://www.youtube.com/@아삼썬 | 유소년 | U10 1 | 1 | 1 | 1 | 0 |  |
| 322 | 호현시가(家) | https://www.youtube.com/@hohyunsiga | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 323 | 농구바라기 | https://www.youtube.com/@pcshand2 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 324 | 켁쏘티비 | https://www.youtube.com/@켁쏘티비 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 325 | 농구곰T V | https://www.youtube.com/@TV-pq5rh | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 326 | 박민수 PARKSTAR | https://www.youtube.com/@parkstar_7 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 327 | S.J Hwang | https://www.youtube.com/@s.jhwang7316 | 유소년 | U11 1 | 1 | 1 | 1 | 0 |  |
| 328 | 하준우 농구일기 | https://www.youtube.com/@hopper.junwoo | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 329 | 스브스스포츠 SUBUSU SPORTS | https://www.youtube.com/@SUBUSUSPORTS | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 330 | TV홍익인간 | https://www.youtube.com/@KOREAN_INFORMATIONS | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 331 | BREEZE브리즈 | https://www.youtube.com/@breeze77777 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 332 | 앤드게임농구 | https://www.youtube.com/@앤드게임농구 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 333 | 김규형 | https://www.youtube.com/@구엉농구성장기 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 334 | 아이스포츠티비isportstv | https://www.youtube.com/@isportstv | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 335 | basketball | https://www.youtube.com/@basketball-o2l | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 336 | 수삼촌 | https://www.youtube.com/@건농즐농해요 | 엘리트 | 고등부 1 | 1 | 1 | 1 | 0 |  |
| 337 | 무주중농구부 | https://www.youtube.com/@mujubasketball | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 338 | 고령군농구협회 | https://www.youtube.com/@고령군농구협회-k5u | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 339 | Norbert Sport Talk | https://www.youtube.com/@N_music250 | 엘리트 | 대학부 1 | 1 | 1 | 1 | 0 |  |
| 340 | 유타콩 | https://www.youtube.com/@dkfxhdaos | 엘리트 | 고등부 1 | 1 | 1 | 1 | 0 |  |
| 341 | Ha | https://www.youtube.com/@Ha_lee16 | 유소년 | U15 1 | 1 | 1 | 1 | 0 |  |
| 342 | 농농농구 | https://www.youtube.com/@basbasbasket | 유소년 | U15 1 | 1 | 1 | 1 | 0 |  |
| 343 | 탁구는 영화다 Lite | https://www.youtube.com/@gym8908 | 유소년 | U11 1 | 1 | 1 | 1 | 0 |  |
| 344 | 지환바스켓 JihwanBasket | https://www.youtube.com/@JihwanBasket5512 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 345 | 동동팜 | https://www.youtube.com/@동동팜d | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 346 | BALLNERD | https://www.youtube.com/@박세민-z7y | 유소년 | U11 1 | 1 | 1 | 1 | 0 |  |
| 347 | BOGYEOM_DREAM | https://www.youtube.com/@BOGYEOM_DREAM | 유소년 | U11 1 | 1 | 1 | 1 | 0 |  |
| 348 | 비비농구클럽 | https://www.youtube.com/@비비농구클럽 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 349 | foriand Joo | https://www.youtube.com/@JoosunghanTV | 유소년 | U15 1 | 1 | 1 | 1 | 0 |  |
| 350 | 아산삼성16년생 | https://www.youtube.com/@유일상 | 유소년 | U10 1 | 1 | 1 | 1 | 0 |  |
| 351 | UUCM Beast | https://www.youtube.com/@uucmbeast5017 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 352 | 수성구농구협회 | https://www.youtube.com/@수성구농구협회 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 353 | ForYouTube[포유튜브] | https://www.youtube.com/@foru0817 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 354 | 체육 동우쌤 | https://www.youtube.com/@체육동우쌤 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 355 | 육복히 | https://www.youtube.com/@육복히 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 356 | Lee | https://www.youtube.com/@공만있으면 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 357 | 서울대학교 방송 SUB | https://www.youtube.com/@onairsub | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 358 | 이형주교수의 농구학 | https://www.youtube.com/@coachsabu | 엘리트 | 대학부 1 | 1 | 1 | 1 | 0 |  |
| 359 | 민재농구스토리 | https://www.youtube.com/@Minjae1010 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 360 | STUDIO_ROKEUN | https://www.youtube.com/@daniel0912-h9o | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 361 | BOUNCE NEWS | https://www.youtube.com/@bounce_news | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 362 | 농번기 | https://www.youtube.com/@농번기온다 | 유소년 | U15 1 | 1 | 1 | 1 | 0 |  |
| 363 | 재희 정 | https://www.youtube.com/@재희정-k8n | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 364 | MS S | https://www.youtube.com/@mss6385 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 365 | jomyungelight | https://www.youtube.com/@jomyungelight | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 366 | 요비코비농구 | https://www.youtube.com/@SOLID_24 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 367 | Son's basketball | https://www.youtube.com/@sonsbasketball | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 368 | [Swish Brothers] | https://www.youtube.com/@SB_basketball | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 369 | 제농회 JBLC No.77 | https://www.youtube.com/@JBLC_No77 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 370 | 충남대학교 스포츠클럽 백마리그 농구 사무국 | https://www.youtube.com/@cnu.sportsclub.basketball.2024 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 371 | 피지컬e | https://www.youtube.com/@smh_pe88 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 372 | 미어 바스켓볼 MEAR BASKETBALL | https://www.youtube.com/@mear.basketball | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 373 | 안여사브이로그 | https://www.youtube.com/@안여사브이로그 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 374 | 박찬영 | https://www.youtube.com/@박찬영-d5v | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 375 | 열정은패션 | https://www.youtube.com/@열정낫띵 | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 376 | 쪼르꼬 Cat Zzorkko | https://www.youtube.com/@cat_zzorkko | 유소년 | U15 1 | 1 | 1 | 1 | 0 |  |
| 377 | 유스픽 | https://www.youtube.com/@youthpick-young | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 378 | 진천농구동호회 | https://www.youtube.com/@진천농구동호회 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 379 | GN CHOI | https://www.youtube.com/@gyunamchoi | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 380 | 가평농구팀 트랩 GP_TRAP | https://www.youtube.com/@gp_trap9297 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 381 | 에어지니 | https://www.youtube.com/@에어지니-i9m | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 382 | 김지훈 | https://www.youtube.com/@bros9827 | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 383 | 충청북도농구협회 | https://www.youtube.com/@CBBA2025 | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 384 | Step Back 장인 | https://www.youtube.com/@setpbackjangin | 동호회 | 동호회 1 | 1 | 1 | 1 | 0 |  |
| 385 | 성남고등학교 방송부 COSMOS | https://www.youtube.com/@SNHS_COSMOS | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 386 | Rio | https://www.youtube.com/@rio_heim | 3x3 | 3x3 1 | 1 | 1 | 1 | 0 |  |
| 387 | KDY | https://www.youtube.com/@kdyyyyyyyyyyy | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 388 | 올댓바스켓_AllThatBasket | https://www.youtube.com/@AllThatBasket | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 389 | 스포츠클래식 SportsClassic | https://www.youtube.com/@sportsclassic | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 390 | SK knights | https://www.youtube.com/@knightsSK | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 391 | 덩크부부tv | https://www.youtube.com/@dunkbubutv | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 392 | 업스포츠 구성점 | https://www.youtube.com/@upsports_gusung | 유소년 | U12 1 | 1 | 1 | 1 | 0 |  |
| 393 | 동행 스포츠TV | https://www.youtube.com/@동행스포츠TV | 엘리트 | 중등부 1 | 1 | 0 | 0 | 1 |  |
| 394 | 상명중역사샘 | https://www.youtube.com/@상명중역사샘 | 엘리트 | 중등부 1 | 1 | 0 | 0 | 1 |  |
| 395 | 퉁퉁퉁-Youtube | https://www.youtube.com/@guil_basket | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 396 | 춘천스포츠클럽 | https://www.youtube.com/@춘천스포츠클럽-s7w | 엘리트 | 중등부 1 | 1 | 0 | 0 | 1 |  |
| 397 | 옴니QUEEN | https://www.youtube.com/@omni_QUEEN18 | 엘리트 | 중등부 1 | 1 | 0 | 0 | 1 |  |
| 398 | 경기외고 방송부 CHIME | https://www.youtube.com/@chachaming_ | 엘리트 | 중등부 1 | 1 | 0 | 0 | 1 |  |
| 399 | BMW 공식 딜러 도이치 모터스 | https://www.youtube.com/@deutschmotors | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 400 | 병준조 | https://www.youtube.com/@병준조-j1y | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 401 | ILLIT | https://www.youtube.com/@ILLIT_official | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 402 | 벌말초 농구부 | https://www.youtube.com/@beolmal | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 403 | 유태복TV | https://www.youtube.com/@유태복TV | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 404 | KOVO | https://www.youtube.com/@KOVOvolley | 엘리트 | 중등부 1 | 1 | 0 | 0 | 1 |  |
| 405 | 썸 TV [부산은행 BNK 썸 여자프로농구단] | https://www.youtube.com/@bnktv9784 | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 |  |
| 406 | KBS Entertain | https://www.youtube.com/@KBSEnt | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 | 범용 방송 채널 |
| 407 | 인성여자고등학교홍보채널 | (URL 미확보) | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 |  |
| 408 | 김승현의 공놀이 | https://www.youtube.com/@playingball-sh | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 |  |
| 409 | 윤서진 | https://www.youtube.com/@윤서진-x2m | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 |  |
| 410 | 앵수몬 유튜브🏐 | https://www.youtube.com/@Angsoomonyoutube | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 |  |
| 411 | 은농 | https://www.youtube.com/@농구-x3p | 유소년 | U11 1 | 1 | 0 | 0 | 1 |  |
| 412 | 미르네 농구 기록. | https://www.youtube.com/@미르네농구기록 | 유소년 | U12 1 | 1 | 0 | 0 | 1 |  |
| 413 | 제천뉴스윈 | https://www.youtube.com/@01088675368 | 유소년 | U12 1 | 1 | 0 | 0 | 1 | 범용 방송 채널 |
| 414 | 한국농구발전연구소 | https://www.youtube.com/@한국농구발전연구소 | 유소년 | U12 1 | 1 | 0 | 0 | 1 |  |
| 415 | 지땡지땡 | https://www.youtube.com/@지땡지땡 | 유소년 | U12 1 | 1 | 0 | 0 | 1 |  |
| 416 | 제천시야구협회(송학구장) | https://www.youtube.com/@제천사회인야구 | 유소년 | U12 1 | 1 | 0 | 0 | 1 |  |
| 417 | 양구 스포츠 | https://www.youtube.com/@양구스포츠 | 유소년 | U10 1 | 1 | 0 | 0 | 1 |  |
| 418 | 차현덕 | https://www.youtube.com/@차현덕-f1l | 유소년 | U10 1 | 1 | 0 | 0 | 1 |  |
| 419 | 팀시리우스 | https://www.youtube.com/@SSAteamsirius | 유소년 | U11 1 | 1 | 0 | 0 | 1 |  |
| 420 | KYBL | (URL 미확보) | 유소년 | U11 1 | 1 | 0 | 0 | 1 |  |
| 421 | PD 김현중 | https://www.youtube.com/@pd_kimhyunjoong | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 422 | 한국해양대학교 방송국 MOBS | https://www.youtube.com/@mobs3110 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 | 범용 방송 채널 |
| 423 | 신목고 배구부 | https://www.youtube.com/@신목고배구부 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 424 | 비디오테이프 | https://www.youtube.com/@VIDEOTAPE_PICKUP | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 425 | 김경헌 | https://www.youtube.com/@김경헌-c8p | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 426 | 수랭이디딤돌 | https://www.youtube.com/@수랭이디딤돌 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 427 | Yushin Cho | https://www.youtube.com/@YushinChoBasketballlife | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 428 | 강릉 🏀농구 바몬즈(구 왕상현) | https://www.youtube.com/@왕상현 | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 429 | LGsakers | https://www.youtube.com/@LGsakers | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 430 | WE FLASH | https://www.youtube.com/@TEAMFLASH-e5d | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 431 | 권혁준 바스켓볼 | https://www.youtube.com/@KwonHJ.Basketball | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 |  |
| 432 | 불낙심판 | https://www.youtube.com/@불낙심판 | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 433 | 2in1 | https://www.youtube.com/@in-hu4rd | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 |  |
| 434 | 대한하키협회 | https://www.youtube.com/@대한하키협회 | 엘리트 | 중등부 1 | 1 | 0 | 0 | 1 |  |
| 435 | 윤동준 농구 | https://www.youtube.com/@yoon-dj | 엘리트 | 중등부 1 | 1 | 0 | 0 | 1 |  |
| 436 | 양승화 | (URL 미확보) | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 437 | 홍지우 | https://www.youtube.com/@홍지우-z7m | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 438 | 농구 민자매 | https://www.youtube.com/@Kimgisa. | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 439 | JJ_’s basketball | https://www.youtube.com/@user-MagicNo.3 | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 440 | 봉의고등학교 학생회 | (URL 미확보) | 엘리트 | 고등부 1 | 1 | 0 | 0 | 1 |  |
| 441 | SIBA BASKETBALL | https://www.youtube.com/@SIBABASKETBALL | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 442 | DavidKang56 | https://www.youtube.com/@HatsumK | 엘리트 | 대학부 1 | 1 | 0 | 0 | 1 |  |
| 443 | 빕빕고 | https://www.youtube.com/@bipbip_go | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 444 | myeongpyo hong | https://www.youtube.com/@mphong65 | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |
| 445 | 대동초 축구부 29기  (2013년생) | https://www.youtube.com/@ddefc29th | 유소년 | U10 1 | 1 | 0 | 0 | 1 |  |
| 446 | 축구짜니 | https://www.youtube.com/@futbolZzanny | 유소년 | U10 1 | 1 | 0 | 0 | 1 |  |
| 447 | JK PARK | https://www.youtube.com/@fcu1047 | 유소년 | U10 1 | 1 | 0 | 0 | 1 |  |
| 448 | TEAM6 FC [팀식스 유소년축구클럽] | https://www.youtube.com/@team6fc829 | 유소년 | U10 1 | 1 | 0 | 0 | 1 |  |
| 449 | 팀시리우스 | https://www.youtube.com/@SSA-dm3cl | 유소년 | U15 1 | 1 | 0 | 0 | 1 |  |
| 450 | 유소망 | https://www.youtube.com/@유소망-w1i | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 451 | _Basket Choi | https://www.youtube.com/@_basketchoi5795 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 452 | SOUL 농구 | https://www.youtube.com/@SOULBASKETBALLTEAM | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 453 | FIRST BASKETBALL[거창스포츠클럽] | https://www.youtube.com/@firstbasketball6558 | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 454 | 케이비씨Ju | https://www.youtube.com/@ju9853 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 455 | Jumbo basketball | https://www.youtube.com/@하웅빈-x8f | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 456 | 10류 스포츠 | https://www.youtube.com/@10류스포츠 | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 457 | 은정 [Eunjung YouTube] | https://www.youtube.com/@eunjung_s2 | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 458 | 농구분석가 농떼르만 [김진용] | https://www.youtube.com/@NongTTe-Basketball | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 459 | 한준혁 | https://www.youtube.com/@hot_junhyuk | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 460 | 시그널농구리그 (시그널농구리그) | https://www.youtube.com/@시그널농구리그 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 461 | CH_KIM | https://www.youtube.com/@chkimyong | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 462 | 대전광역시농구협회 | https://www.youtube.com/@대전광역시농구협회 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 463 | 클러치타임 | https://www.youtube.com/@클러치타임-x9e | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 464 | woo hyun lee | https://www.youtube.com/@woohyunlee4801 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 465 | 카이리 | https://www.youtube.com/@카이리-q9l | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 466 | 사냥하는산양 | https://www.youtube.com/@사냥하는산양 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 467 | 이준걸 | https://www.youtube.com/@이준걸-x1r | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 468 | 순광패밀리 | https://www.youtube.com/@순광패밀리_배구 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 469 | Byul | https://www.youtube.com/@sba0505 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 470 | 목포하나클럽 | https://www.youtube.com/@MOKPO_HANA | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 471 | 광주 문정배구클럽 | https://www.youtube.com/@광주문정배구클럽 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 472 | 옥천향수리그 | (URL 미확보) | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 473 | 양세바리의 농구 영상 | https://www.youtube.com/@양세바리의농구영상 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 474 | DGZ & JB 배구시합영상 | https://www.youtube.com/@DGZ-eo7dp | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 475 | R7 VC배정남 (volleyball club) | https://www.youtube.com/@r7vc475 | 동호회 | 동호회 1 | 1 | 0 | 0 | 1 |  |
| 476 | 하얀그림자. | https://www.youtube.com/@하얀그림자-q7p | 유소년 | U10 1 | 1 | 0 | 0 | 1 |  |
| 477 | 사커클럽의왕정우 | https://www.youtube.com/@사커클럽의왕정우 | 유소년 | U10 1 | 1 | 0 | 0 | 1 |  |
| 478 | 용인 FCU15 홍영빈 축구이야기 | https://www.youtube.com/@hyb11 | 유소년 | U11 1 | 1 | 0 | 0 | 1 |  |
| 479 | 한국유소년농구연맹 | https://www.youtube.com/@한국유소년농구연맹 | 유소년 | U11 1 | 1 | 0 | 0 | 1 |  |
| 480 | [EHF]  Eun&Han's Family | https://www.youtube.com/@eun9696 | 유소년 | U11 1 | 1 | 0 | 0 | 1 |  |
| 481 | 인천광역시  동부교육장배 학교스포츠클럽 | https://www.youtube.com/@동부교육청스포츠클럽 | 유소년 | U15 1 | 1 | 0 | 0 | 1 |  |
| 482 | 슬기로운학교생활 | https://www.youtube.com/@leesy0527 | 3x3 | 3x3 1 | 1 | 0 | 0 | 1 |  |
| 483 | 이응효 | https://www.youtube.com/@이응효 | 엘리트 | 초등부 1 | 1 | 0 | 0 | 1 |  |

- `DB 경기`가 `DB 영상`보다 큰 채널은 대회 중계 통영상(1영상 다경기)을 올리는 협회·연맹 채널이다.
- `범용 방송 채널`은 농구 외 콘텐츠 비중이 커서 게재위치로 쓰면 예산이 분산된다. 3장 목록에서는 제외했다.

## 3. 종별별 채널 URL 목록 (Google Ads 복사용)

사용법: Google Ads → 캠페인 → 광고그룹 → **콘텐츠 → 게재위치 → 게재위치 수정 → 여러 게재위치 입력**에 아래 블록을 그대로 붙여 넣는다(한 줄에 하나). 핸들(@) 주소가 인식되지 않는 채널은 같은 화면의 YouTube 채널 검색에서 2장의 채널명으로 찾으면 된다.

포함 기준: 해당 종별 영상이 3개 이상이거나, 1개 이상이면서 그 채널의 최다 종별인 경우. 범용 방송 채널과 URL 미확보 채널은 제외. 해당 종별 영상 수가 많은 순.

### 유소년 U10 (U8~U10) — 42개 채널

```text
https://www.youtube.com/@basket-lab
https://www.youtube.com/@BDRBASKET
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@Routine91
https://www.youtube.com/@%EC%95%84%EC%9D%B4%EB%A0%88%EC%BD%94%EB%93%9C
https://www.youtube.com/@%ED%9B%84%EC%95%84%EC%9C%A02865
https://www.youtube.com/@hr_215
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@HoopBeatsTV
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%86%8D%EA%B5%AC%EB%8F%99%ED%98%B8%EC%9D%B8%EB%93%A4%EC%9D%98%EB%B0%A9
https://www.youtube.com/@i-league6904
https://www.youtube.com/@ygseo99
https://www.youtube.com/@SPORTSBQ
https://www.youtube.com/@jiwanhoops
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EC%B4%88%EB%93%B1%EB%86%8D%EA%B5%AC%EC%97%B0%EB%A7%B9
https://www.youtube.com/@TV-mq1se
https://www.youtube.com/@jhlim9015
https://www.youtube.com/@lklklk2410
https://www.youtube.com/@onkbl
https://www.youtube.com/@%EC%A0%84%EC%A3%BCJJ
https://www.youtube.com/@sarangsports
https://www.youtube.com/@basket-ball-f1k
https://www.youtube.com/@liveonmedia01
https://www.youtube.com/@mr.kyleso2688
https://www.youtube.com/@chanTV-l7w
https://www.youtube.com/@chaemin8902
https://www.youtube.com/@basketbeater0505
https://www.youtube.com/@spirit2363
https://www.youtube.com/@skillfactoryjunior
https://www.youtube.com/@%EB%8D%94%EA%B7%B8%EB%A6%BFBornin2013
https://www.youtube.com/@%EA%B9%80%EC%86%8C%ED%9D%AC-i8z8c
https://www.youtube.com/@ryankang7858
https://www.youtube.com/@%EC%95%84%EC%82%BC%EC%8D%AC
https://www.youtube.com/@%EC%9C%A0%EC%9D%BC%EC%83%81
https://www.youtube.com/@%EC%96%91%EA%B5%AC%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@%EC%B0%A8%ED%98%84%EB%8D%95-f1l
https://www.youtube.com/@ddefc29th
https://www.youtube.com/@futbolZzanny
https://www.youtube.com/@fcu1047
https://www.youtube.com/@team6fc829
https://www.youtube.com/@%ED%95%98%EC%96%80%EA%B7%B8%EB%A6%BC%EC%9E%90-q7p
https://www.youtube.com/@%EC%82%AC%EC%BB%A4%ED%81%B4%EB%9F%BD%EC%9D%98%EC%99%95%EC%A0%95%EC%9A%B0
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 농구연구소 B-LAB | 140 | 947 |
| [BDR]동아리농구방 | 78 | 630 |
| KBA Live | 30 | 241 |
| 루틴 | 19 | 36 |
| 아이레코드 | 17 | 61 |
| 후아유 | 12 | 12 |
| 농구선수 이하랑 | 9 | 30 |
| iTOP21sports | 8 | 99 |
| HoopBeats | 8 | 52 |
| 울산농구인의 방 | 7 | 144 |
| KBA Live2 | 7 | 27 |
| 김은석 | 6 | 9 |
| SPORTS BQ | 6 | 6 |
| JWAN HOOPS | 5 | 6 |
| 한국초등농구연맹 | 4 | 56 |
| 팀파이브바스켓볼TV | 4 | 46 |
| Jh Lim | 4 | 5 |
| kwonda | 4 | 4 |
| KBL TV | 3 | 17 |
| 전주JJ SPORTS | 3 | 16 |
| 사랑스포츠 | 3 | 7 |
| 전진환 | 3 | 4 |
| 라이브온 미디어 | 3 | 3 |
| Mr. Kyle So | 3 | 3 |
| chan | 2 | 2 |
| MJ HOOPER | 2 | 2 |
| 바스켓비터즈_Of_더그릿 | 2 | 2 |
| 홍spirit | 1 | 1 |
| KCC 이지스 유소년 대표팀 스킬팩토리 주니어 | 1 | 1 |
| 더그릿 Born in 2013 | 1 | 1 |
| 김소희 | 1 | 1 |
| Ryan kang | 1 | 1 |
| 아삼썬 2015년생 (🏀No.12 챔's) | 1 | 1 |
| 아산삼성16년생 | 1 | 1 |
| 양구 스포츠 | 1 | 1 |
| 차현덕 | 1 | 1 |
| 대동초 축구부 29기  (2013년생) | 1 | 1 |
| 축구짜니 | 1 | 1 |
| JK PARK | 1 | 1 |
| TEAM6 FC [팀식스 유소년축구클럽] | 1 | 1 |
| 하얀그림자. | 1 | 1 |
| 사커클럽의왕정우 | 1 | 1 |

</details>

### 유소년 U12 (U11~U12) — 141개 채널

```text
https://www.youtube.com/@basket-lab
https://www.youtube.com/@BDRBASKET
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@TV-qy9mv
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%86%8D%EA%B5%AC%EB%8F%99%ED%98%B8%EC%9D%B8%EB%93%A4%EC%9D%98%EB%B0%A9
https://www.youtube.com/@HoopBeatsTV
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@Team_kck
https://www.youtube.com/@%EC%95%84%EC%9D%B4%EB%A0%88%EC%BD%94%EB%93%9C
https://www.youtube.com/@songpachangs
https://www.youtube.com/@%EC%96%91%EC%A3%BC%ED%82%A4%EC%9B%80%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@%ED%95%8D%EC%AA%BC
https://www.youtube.com/@hr_215
https://www.youtube.com/@gmcty321
https://www.youtube.com/@%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91-y5b
https://www.youtube.com/@%EC%9A%B0%EC%95%84%EB%9E%98%ED%98%95%EC%A0%9C
https://www.youtube.com/@%ED%96%89%EB%B3%B5%EB%B0%94%EC%9D%B4%EB%9F%AC%EC%8A%A4-n2y
https://www.youtube.com/@B.I.Y9
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EB%9E%91%EB%86%80%EC%9E%90
https://www.youtube.com/@JIHOO.NO5
https://www.youtube.com/@saylove1130
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@TV-mq1se
https://www.youtube.com/@JUNWOOLEE515
https://www.youtube.com/@Routine91
https://www.youtube.com/@team6basketball595
https://www.youtube.com/@%EC%A0%84%EC%A3%BCJJ
https://www.youtube.com/@%EC%9D%B8%EB%82%A8%ED%95%B4%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@%EC%A0%84%EC%A3%BC%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD%EB%86%8D%EA%B5%AC%ED%8C%80
https://www.youtube.com/@twelvemedia
https://www.youtube.com/@%EA%B2%9C%EB%8F%8C%EB%A6%AC-e4q
https://www.youtube.com/@team6basketball3
https://www.youtube.com/@%EA%B5%AC%EB%A6%AC%EB%A6%AC%EC%96%BC%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@i-league6904
https://www.youtube.com/@%EA%B9%80%EB%B3%91%ED%95%84-n1s
https://www.youtube.com/@%EC%86%90%EB%AF%BC%EC%9A%B0-m8o
https://www.youtube.com/@s_yoonje
https://www.youtube.com/@%EC%A7%80%ED%98%95%EB%86%8D%EA%B5%AC%EA%B8%B0%EB%A1%9D
https://www.youtube.com/@%EC%9A%B0%EC%95%84%ED%95%9C%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@%EC%9D%98%EC%A0%95%EB%B6%80%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@%EC%B0%AC%ED%98%B8%EC%9D%98%EB%86%8D%EA%B5%AC
https://www.youtube.com/@kjh33718
https://www.youtube.com/@treecode
https://www.youtube.com/@ulsanmid
https://www.youtube.com/@sonofbasketball
https://www.youtube.com/@hyepooh
https://www.youtube.com/@%EB%AA%A8%EB%AA%A8%EC%83%A4%EB%84%AC
https://www.youtube.com/@%EA%B9%80%EC%88%98%EB%AF%BC-i7f5n
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EC%B4%88%EB%93%B1%EB%86%8D%EA%B5%AC%EC%97%B0%EB%A7%B9
https://www.youtube.com/@onkbl
https://www.youtube.com/@eunsoulmate
https://www.youtube.com/@yh_movie
https://www.youtube.com/@lsb415
https://www.youtube.com/@ktyky22
https://www.youtube.com/@%EA%B9%80%EC%9A%A9%EC%88%98-q2j
https://www.youtube.com/@No.5%EC%98%A4%EC%A3%BC%EC%9B%90
https://www.youtube.com/@%EA%B9%80%EB%8F%84%EC%9C%A4-t7x-w3t
https://www.youtube.com/@donghasoccer
https://www.youtube.com/@LegendaryMasterma
https://www.youtube.com/@Yenooh
https://www.youtube.com/@GEOCHANG_BASKETBALL
https://www.youtube.com/@hwashin83
https://www.youtube.com/@RAEYONG
https://www.youtube.com/@hankibumbasketball
https://www.youtube.com/@basket_clutchs
https://www.youtube.com/@DaeguBasketballAssociation
https://www.youtube.com/@ygseo99
https://www.youtube.com/@SuperTeammo
https://www.youtube.com/@kjej0906
https://www.youtube.com/@GimpoHoopstar
https://www.youtube.com/@jby1sport
https://www.youtube.com/@DIT%EB%86%8D%EA%B5%AC
https://www.youtube.com/@story8514
https://www.youtube.com/@%EC%9E%A5%EC%B1%84%EC%9B%90-b1k
https://www.youtube.com/@%EA%B3%A0%EC%B0%BD%EA%B3%A0%EB%93%B1%ED%95%99%EA%B5%90
https://www.youtube.com/@%EA%B9%80%EC%A0%95%ED%98%B8-k4m
https://www.youtube.com/@GTO_Yoon
https://www.youtube.com/@%EB%A6%AC%EC%96%BC%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@mrkemi99
https://www.youtube.com/@JNG%EA%B2%BD%EA%B8%B0%EC%98%81%EC%83%81
https://www.youtube.com/@%ED%8C%8C%EC%A3%BC%EC%8D%AC%EB%8D%94%EC%8A%A4
https://www.youtube.com/@%ED%95%9C%EC%A4%80-d9p
https://www.youtube.com/@j123pd
https://www.youtube.com/@%EC%A0%84%EB%9D%BC%EC%A4%91%EB%86%8D%EA%B5%AC%EB%B6%80
https://www.youtube.com/@%ED%8F%AC%EB%B9%84%EC%8A%A4%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD
https://www.youtube.com/@%ED%83%9C%ED%83%9C%EA%B8%B0-e1e
https://www.youtube.com/@bingoman123
https://www.youtube.com/@cotion61
https://www.youtube.com/@dadandson1668
https://www.youtube.com/@%ED%8A%BC%ED%8A%BC%ED%95%9CJnJ
https://www.youtube.com/@%EB%B9%B5%EA%B6%8C-jyk
https://www.youtube.com/@%EB%A6%AC%ED%8B%80%EC%BB%A4%EB%A6%AC%ED%95%98%EB%9E%91LittleCurryH
https://www.youtube.com/@leedragon6543
https://www.youtube.com/@bbquicktv
https://www.youtube.com/@%EC%86%A1%EC%8A%B9%EC%9C%A4-s5u
https://www.youtube.com/@high_p_sports
https://www.youtube.com/@ehyungpark1195
https://www.youtube.com/@mkkon76
https://www.youtube.com/@joshua-gv9qe
https://www.youtube.com/@%EC%86%8C%EC%86%8C%EC%9E%90%EB%A7%A4%EC%95%84%EB%B9%A0
https://www.youtube.com/@%EC%A0%95%EC%9D%80%EC%A3%BC-c8f
https://www.youtube.com/@seunghoonlee84
https://www.youtube.com/@sjkim0514
https://www.youtube.com/@MJ-xk7fz
https://www.youtube.com/@hohyunsiga
https://www.youtube.com/@pcshand2
https://www.youtube.com/@s.jhwang7316
https://www.youtube.com/@hopper.junwoo
https://www.youtube.com/@SUBUSUSPORTS
https://www.youtube.com/@mujubasketball
https://www.youtube.com/@gym8908
https://www.youtube.com/@JihwanBasket5512
https://www.youtube.com/@%EB%8F%99%EB%8F%99%ED%8C%9Cd
https://www.youtube.com/@%EB%B0%95%EC%84%B8%EB%AF%BC-z7y
https://www.youtube.com/@BOGYEOM_DREAM
https://www.youtube.com/@%EB%B9%84%EB%B9%84%EB%86%8D%EA%B5%AC%ED%81%B4%EB%9F%BD
https://www.youtube.com/@foru0817
https://www.youtube.com/@Minjae1010
https://www.youtube.com/@daniel0912-h9o
https://www.youtube.com/@SB_basketball
https://www.youtube.com/@JBLC_No77
https://www.youtube.com/@%EB%B0%95%EC%B0%AC%EC%98%81-d5v
https://www.youtube.com/@%EC%97%B4%EC%A0%95%EB%82%AB%EB%9D%B5
https://www.youtube.com/@youthpick-young
https://www.youtube.com/@gyunamchoi
https://www.youtube.com/@SNHS_COSMOS
https://www.youtube.com/@kdyyyyyyyyyyy
https://www.youtube.com/@AllThatBasket
https://www.youtube.com/@sportsclassic
https://www.youtube.com/@knightsSK
https://www.youtube.com/@dunkbubutv
https://www.youtube.com/@upsports_gusung
https://www.youtube.com/@%EB%86%8D%EA%B5%AC-x3p
https://www.youtube.com/@%EB%AF%B8%EB%A5%B4%EB%84%A4%EB%86%8D%EA%B5%AC%EA%B8%B0%EB%A1%9D
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EB%86%8D%EA%B5%AC%EB%B0%9C%EC%A0%84%EC%97%B0%EA%B5%AC%EC%86%8C
https://www.youtube.com/@%EC%A7%80%EB%95%A1%EC%A7%80%EB%95%A1
https://www.youtube.com/@%EC%A0%9C%EC%B2%9C%EC%82%AC%ED%9A%8C%EC%9D%B8%EC%95%BC%EA%B5%AC
https://www.youtube.com/@SSAteamsirius
https://www.youtube.com/@hyb11
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EC%9C%A0%EC%86%8C%EB%85%84%EB%86%8D%EA%B5%AC%EC%97%B0%EB%A7%B9
https://www.youtube.com/@eun9696
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 농구연구소 B-LAB | 345 | 947 |
| [BDR]동아리농구방 | 229 | 630 |
| KBA Live | 98 | 241 |
| 득점왕TV  김포SK 검단 엘리트 농구교실 | 49 | 88 |
| 울산농구인의 방 | 43 | 144 |
| HoopBeats | 38 | 52 |
| iTOP21sports | 33 | 99 |
| Team KCK | 33 | 38 |
| 아이레코드 | 30 | 61 |
| 송파창스 | 29 | 33 |
| 정관장 x 양주 키움 농구교실 | 28 | 43 |
| S&K U-12 | 25 | 25 |
| 농구선수 이하랑 | 21 | 30 |
| 김포sk DY엘리트농구 | 21 | 25 |
| 서울특별시 농구협회 | 20 | 27 |
| 우아래형제 | 18 | 20 |
| 농구찐 | 16 | 37 |
| No.9 방인영 | 16 | 16 |
| 농구랑놀자 | 15 | 32 |
| JIHOO.NO5 | 14 | 18 |
| jjong | 14 | 16 |
| 이준희 | 13 | 128 |
| 팀파이브바스켓볼TV | 13 | 46 |
| tony Lee | 13 | 38 |
| 루틴 | 13 | 36 |
| Team6 Basketball 팀식스 중3 | 13 | 23 |
| 전주JJ SPORTS | 13 | 16 |
| 인남해스포츠 | 13 | 13 |
| 전주스포츠클럽농구팀 | 11 | 20 |
| 트웰브미디어 | 11 | 17 |
| 겜돌리 | 11 | 16 |
| Team6 Basketball 팀식스 농구 중1 | 11 | 11 |
| 구리리얼농구교실 | 10 | 33 |
| KBA Live2 | 10 | 27 |
| 더그릿 라이브방송(u12,고등부) | 10 | 16 |
| PianoGroovesBass | 10 | 10 |
| 농구기록장 | 10 | 10 |
| 아산 우리 U12대표팀 | 9 | 10 |
| 우아한스포츠 | 9 | 10 |
| 의정부시농구협회 | 8 | 41 |
| 찬호의농구 | 8 | 34 |
| 소도서관 | 8 | 8 |
| TRΞECODE | 8 | 8 |
| 울산엠아이디농구단 | 7 | 29 |
| Son of basketball | 6 | 9 |
| riccone choi | 6 | 7 |
| 승우승현 | 6 | 7 |
| 우유아빠 농구 | 6 | 6 |
| 한국초등농구연맹 | 5 | 56 |
| KBL TV | 5 | 17 |
| eunsoulmate🎨🏀 | 5 | 7 |
| 정영화 | 5 | 6 |
| 백곰 is | 5 | 5 |
| 김태용 | 5 | 5 |
| 김용수 | 5 | 5 |
| No.5 오주원 | 5 | 5 |
| 김도윤 농구영상🏀 | 4 | 11 |
| 축구신동하TV x RUHA Basketball | 4 | 6 |
| 전설의마선생 | 4 | 5 |
| Yenooh | 4 | 5 |
| Again | 4 | 5 |
| 천호진 | 4 | 4 |
| 래용 | 4 | 4 |
| 한기범농구교실(Hankibum's Basketball) | 4 | 4 |
| basket_clutchs | 4 | 4 |
| Daegu Basketball Association | 3 | 15 |
| 김은석 | 3 | 9 |
| SuperTeammo | 3 | 6 |
| 후현하_농라벨🏀 | 3 | 6 |
| Gimpo Hoopstar | 3 | 3 |
| spkt | 3 | 3 |
| DIT농구 | 3 | 3 |
| 고구마tv | 3 | 3 |
| 장채원 | 3 | 3 |
| 고창고등학교 | 3 | 3 |
| 김정호 | 3 | 3 |
| YOON | 2 | 4 |
| 리얼농구교실 | 2 | 3 |
| 환상의 케미 | 2 | 3 |
| JNG 경기 영상 | 2 | 2 |
| 삼성썬더스 파주운정점 | 2 | 2 |
| 한준 | 2 | 2 |
| 이대훈 | 2 | 2 |
| 전라중농구부 | 2 | 2 |
| 포비스 스포츠 클럽 | 2 | 2 |
| S&K U-14 | 2 | 2 |
| BINGOMAN | 2 | 2 |
| cotion61 | 2 | 2 |
| Underdog Club Basketball(Dad and Son) | 2 | 2 |
| J&J | 1 | 2 |
| 현이 정이의 농구 저장소 | 1 | 2 |
| 리틀커리 하랑 [ Little Curry HARANG ] | 1 | 2 |
| kai basketball | 1 | 2 |
| 바스켓퀵티비 | 1 | 2 |
| 송승윤 | 1 | 1 |
| 하이피스포츠 | 1 | 1 |
| EHYUNG PARK | 1 | 1 |
| 문경곤 | 1 | 1 |
| joshua | 1 | 1 |
| 소소자매 아빠 | 1 | 1 |
| 농친놈 에미^^;; | 1 | 1 |
| seung hoon lee | 1 | 1 |
| mom kim | 1 | 1 |
| 슛돌이MJ | 1 | 1 |
| 호현시가(家) | 1 | 1 |
| 농구바라기 | 1 | 1 |
| S.J Hwang | 1 | 1 |
| 하준우 농구일기 | 1 | 1 |
| 스브스스포츠 SUBUSU SPORTS | 1 | 1 |
| 무주중농구부 | 1 | 1 |
| 탁구는 영화다 Lite | 1 | 1 |
| 지환바스켓 JihwanBasket | 1 | 1 |
| 동동팜 | 1 | 1 |
| BALLNERD | 1 | 1 |
| BOGYEOM_DREAM | 1 | 1 |
| 비비농구클럽 | 1 | 1 |
| ForYouTube[포유튜브] | 1 | 1 |
| 민재농구스토리 | 1 | 1 |
| STUDIO_ROKEUN | 1 | 1 |
| [Swish Brothers] | 1 | 1 |
| 제농회 JBLC No.77 | 1 | 1 |
| 박찬영 | 1 | 1 |
| 열정은패션 | 1 | 1 |
| 유스픽 | 1 | 1 |
| GN CHOI | 1 | 1 |
| 성남고등학교 방송부 COSMOS | 1 | 1 |
| KDY | 1 | 1 |
| 올댓바스켓_AllThatBasket | 1 | 1 |
| 스포츠클래식 SportsClassic | 1 | 1 |
| SK knights | 1 | 1 |
| 덩크부부tv | 1 | 1 |
| 업스포츠 구성점 | 1 | 1 |
| 은농 | 1 | 1 |
| 미르네 농구 기록. | 1 | 1 |
| 한국농구발전연구소 | 1 | 1 |
| 지땡지땡 | 1 | 1 |
| 제천시야구협회(송학구장) | 1 | 1 |
| 팀시리우스 | 1 | 1 |
| 용인 FCU15 홍영빈 축구이야기 | 1 | 1 |
| 한국유소년농구연맹 | 1 | 1 |
| [EHF]  Eun&Han's Family | 1 | 1 |

</details>

### 유소년 U15 (U13~U18) — 45개 채널

```text
https://www.youtube.com/@basket-lab
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@TV-mq1se
https://www.youtube.com/@%EA%B5%AC%EB%A6%AC%EB%A6%AC%EC%96%BC%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@%EC%B0%AC%ED%98%B8%EC%9D%98%EB%86%8D%EA%B5%AC
https://www.youtube.com/@%ED%96%89%EB%B3%B5%EB%B0%94%EC%9D%B4%EB%9F%AC%EC%8A%A4-n2y
https://www.youtube.com/@BDRBASKET
https://www.youtube.com/@%EC%9D%98%EC%A0%95%EB%B6%80%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@JUNWOOLEE515
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@%EC%95%84%EC%9D%B4%EB%A0%88%EC%BD%94%EB%93%9C
https://www.youtube.com/@i-league6904
https://www.youtube.com/@TV-qy9mv
https://www.youtube.com/@%EC%A0%84%EC%A3%BC%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD%EB%86%8D%EA%B5%AC%ED%8C%80
https://www.youtube.com/@onkbl
https://www.youtube.com/@%EC%A0%84%EC%A3%BC%ED%98%B8%EC%84%B1%EC%A4%91_%EB%86%8D%EA%B5%AC%EB%B6%80
https://www.youtube.com/@team6basketball595
https://www.youtube.com/@%EC%9C%A0%EC%A4%80%EC%9A%A9-i2k
https://www.youtube.com/@%EC%95%88%EC%82%B0TOPbasketball
https://www.youtube.com/@%EA%B9%80%ED%8F%AC%EC%86%8C%EB%85%B8%EB%86%8D%EA%B5%AC%ED%8B%B0%EB%B9%84
https://www.youtube.com/@%EA%B2%9C%EB%8F%8C%EB%A6%AC-e4q
https://www.youtube.com/@%EA%B9%80%EB%B3%91%ED%95%84-n1s
https://www.youtube.com/@sarangsports
https://www.youtube.com/@%ED%81%B4%EB%9F%AC%EC%B9%98%ED%83%80%EC%9E%84%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@%EC%96%91%EC%A3%BC%ED%82%A4%EC%9B%80%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@3X3NSB
https://www.youtube.com/@beatmonster22
https://www.youtube.com/@%EB%B0%B0%ED%99%8D%EA%B7%9C-p3d
https://www.youtube.com/@JBS_LONGSWORD
https://www.youtube.com/@no.fiftyfive
https://www.youtube.com/@%EA%B0%80%EB%9E%98%EB%96%A1%EB%88%84%EB%82%98
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EC%82%BC%ED%98%95%EC%A0%9C
https://www.youtube.com/@%EB%B6%88%EC%82%AC%EC%8B%A0%EC%B6%95%EB%B3%B5%EC%9D%98%EC%A7%80%ED%8C%A1%EC%9D%B4
https://www.youtube.com/@kwangheelee4820
https://www.youtube.com/@tiranium1
https://www.youtube.com/@WKBL_GIRLS
https://www.youtube.com/@rmusashi37
https://www.youtube.com/@Ha_lee16
https://www.youtube.com/@basbasbasket
https://www.youtube.com/@JoosunghanTV
https://www.youtube.com/@%EB%86%8D%EB%B2%88%EA%B8%B0%EC%98%A8%EB%8B%A4
https://www.youtube.com/@cat_zzorkko
https://www.youtube.com/@SSA-dm3cl
https://www.youtube.com/@%EB%8F%99%EB%B6%80%EA%B5%90%EC%9C%A1%EC%B2%AD%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 농구연구소 B-LAB | 150 | 947 |
| KBA Live | 46 | 241 |
| 이준희 | 46 | 128 |
| 팀파이브바스켓볼TV | 25 | 46 |
| 구리리얼농구교실 | 23 | 33 |
| 찬호의농구 | 22 | 34 |
| 농구찐 | 21 | 37 |
| [BDR]동아리농구방 | 20 | 630 |
| 의정부시농구협회 | 18 | 41 |
| tony Lee | 18 | 38 |
| iTOP21sports | 15 | 99 |
| 아이레코드 | 14 | 61 |
| KBA Live2 | 10 | 27 |
| 득점왕TV  김포SK 검단 엘리트 농구교실 | 8 | 88 |
| 전주스포츠클럽농구팀 | 8 | 20 |
| KBL TV | 7 | 17 |
| 전주호성중학교 농구 및 축구부 | 6 | 6 |
| Team6 Basketball 팀식스 중3 | 5 | 23 |
| 유준용 | 5 | 6 |
| 안산TOP basketball | 5 | 5 |
| 김포소노농구티비 | 5 | 5 |
| 겜돌리 | 4 | 16 |
| 더그릿 라이브방송(u12,고등부) | 4 | 16 |
| 사랑스포츠 | 4 | 7 |
| 클러치타임스포츠 | 4 | 5 |
| 정관장 x 양주 키움 농구교실 | 3 | 43 |
| NSB 농심카페 3X3 농구 대회 | 3 | 9 |
| BEAT MONSTER | 3 | 5 |
| 배홍규 | 3 | 4 |
| JBS 장검중학교 방송부 | 3 | 3 |
| SUOH_55 | 2 | 4 |
| 가래떡누나 | 2 | 4 |
| 쓰리에스 | 2 | 3 |
| 축복의지팡이 | 2 | 2 |
| kwanghee lee | 2 | 2 |
| bluesky의 채널 (bluesky) | 1 | 2 |
| W클럽티비 | 1 | 2 |
| LALALULU1214 | 1 | 2 |
| Ha | 1 | 1 |
| 농농농구 | 1 | 1 |
| foriand Joo | 1 | 1 |
| 농번기 | 1 | 1 |
| 쪼르꼬 Cat Zzorkko | 1 | 1 |
| 팀시리우스 | 1 | 1 |
| 인천광역시  동부교육장배 학교스포츠클럽 | 1 | 1 |

</details>

### 엘리트 초등부 — 30개 채널

```text
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EC%B4%88%EB%93%B1%EB%86%8D%EA%B5%AC%EC%97%B0%EB%A7%B9
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EB%9E%91%EB%86%80%EC%9E%90
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@KSSBF_TV
https://www.youtube.com/@basket-lab
https://www.youtube.com/@hsddunkyoutube9708
https://www.youtube.com/@GGD_BASKET
https://www.youtube.com/@choikunman
https://www.youtube.com/@ilixzxili
https://www.youtube.com/@Thek_basketball
https://www.youtube.com/@fivetrue3129
https://www.youtube.com/@%EA%B3%BD%EC%8C%A4%EC%8A%A4%ED%81%B4
https://www.youtube.com/@%EB%A3%A8%EB%82%8C%EC%9E%88%EB%8B%A4
https://www.youtube.com/@%EB%B2%8C%ED%82%A4%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@slowbystiz7215
https://www.youtube.com/@tv-bi2yc
https://www.youtube.com/@dstv9299
https://www.youtube.com/@%EC%B5%9C%EC%8A%B9%ED%98%84-c7e
https://www.youtube.com/@deutschmotors
https://www.youtube.com/@%EB%B3%91%EC%A4%80%EC%A1%B0-j1y
https://www.youtube.com/@ILLIT_official
https://www.youtube.com/@beolmal
https://www.youtube.com/@%EC%9C%A0%ED%83%9C%EB%B3%B5TV
https://www.youtube.com/@%ED%99%8D%EC%A7%80%EC%9A%B0-z7m
https://www.youtube.com/@Kimgisa.
https://www.youtube.com/@user-MagicNo.3
https://www.youtube.com/@SIBABASKETBALL
https://www.youtube.com/@bipbip_go
https://www.youtube.com/@mphong65
https://www.youtube.com/@%EC%9D%B4%EC%9D%91%ED%9A%A8
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 한국초등농구연맹 | 45 | 56 |
| 농구랑놀자 | 14 | 32 |
| KBA Live | 9 | 241 |
| 한국중고농구연맹 \| KSSBF | 9 | 167 |
| 농구연구소 B-LAB | 7 | 947 |
| HSD DUNK Youtube | 5 | 13 |
| 경기도농구협회 | 4 | 39 |
| 농농TV | 4 | 5 |
| 최승브로 | 3 | 4 |
| The K농구리그 | 3 | 3 |
| fivetrue | 2 | 4 |
| 곽쌤스클 | 2 | 2 |
| 루낌있다. | 1 | 1 |
| 벌키농구교실 | 1 | 1 |
| 전형준 | 1 | 1 |
| 농구영상tv | 1 | 1 |
| DsTV “시퓨” | 1 | 1 |
| 초이T | 1 | 1 |
| BMW 공식 딜러 도이치 모터스 | 1 | 1 |
| 병준조 | 1 | 1 |
| ILLIT | 1 | 1 |
| 벌말초 농구부 | 1 | 1 |
| 유태복TV | 1 | 1 |
| 홍지우 | 1 | 1 |
| 농구 민자매 | 1 | 1 |
| JJ_’s basketball | 1 | 1 |
| SIBA BASKETBALL | 1 | 1 |
| 빕빕고 | 1 | 1 |
| myeongpyo hong | 1 | 1 |
| 이응효 | 1 | 1 |

</details>

### 엘리트 중등부 — 28개 채널

```text
https://www.youtube.com/@KSSBF_TV
https://www.youtube.com/@basket-lab
https://www.youtube.com/@GGD_BASKET
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@hsddunkyoutube9708
https://www.youtube.com/@%ED%95%98%EB%A9%B4%ED%95%98%EC%A3%A0
https://www.youtube.com/@iho_finals_basketball_team
https://www.youtube.com/@%EA%B9%80%EB%8C%80%ED%99%98-n1z
https://www.youtube.com/@IRONMAN.LEEteacher
https://www.youtube.com/@%EC%8B%9C%ED%9D%A5TOP2024-m3m
https://www.youtube.com/@%EB%AC%B8%EC%A2%85%EC%9A%B0-r8p
https://www.youtube.com/@%EB%A6%AC%EB%B0%94%EC%99%95%EA%B9%80%EB%A6%AC%EB%B0%94
https://www.youtube.com/@tombseo
https://www.youtube.com/@%EC%99%80%EC%9D%B4%EB%94%94-h2i
https://www.youtube.com/@TV-ru2go
https://www.youtube.com/@%EC%9D%BC%ED%83%9D%EC%96%B4%ED%83%9D
https://www.youtube.com/@%ED%98%84-e6x2b
https://www.youtube.com/@aewolidul
https://www.youtube.com/@SPIKEWAR_official
https://www.youtube.com/@%EC%8B%A0%EC%97%84%EC%A4%91%ED%95%99%EA%B5%90%EB%B0%A9%EC%86%A1%EB%B6%80
https://www.youtube.com/@%EB%8F%99%ED%96%89%EC%8A%A4%ED%8F%AC%EC%B8%A0TV
https://www.youtube.com/@%EC%83%81%EB%AA%85%EC%A4%91%EC%97%AD%EC%82%AC%EC%83%98
https://www.youtube.com/@%EC%B6%98%EC%B2%9C%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD-s7w
https://www.youtube.com/@omni_QUEEN18
https://www.youtube.com/@chachaming_
https://www.youtube.com/@KOVOvolley
https://www.youtube.com/@%EB%8C%80%ED%95%9C%ED%95%98%ED%82%A4%ED%98%91%ED%9A%8C
https://www.youtube.com/@yoon-dj
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 한국중고농구연맹 \| KSSBF | 79 | 167 |
| 농구연구소 B-LAB | 18 | 947 |
| 경기도농구협회 | 15 | 39 |
| 이준희 | 12 | 128 |
| HSD DUNK Youtube | 3 | 13 |
| 하면하죠 | 3 | 3 |
| 이호중 파이널스 여자 농구부 | 2 | 3 |
| 김대환 | 2 | 2 |
| 이선생 | 1 | 2 |
| 시흥TOP2024 | 1 | 2 |
| 문종우 | 1 | 1 |
| 리바왕김리바 | 1 | 1 |
| 서지승의 농구 다이어리 | 1 | 1 |
| 와이디 | 1 | 1 |
| 쏭킬런TV | 1 | 1 |
| 일택어택 | 1 | 1 |
| 김동현 | 1 | 1 |
| 애월아이둘 | 1 | 1 |
| 스파이크워 | 1 | 1 |
| 신엄중학교 방송부 | 1 | 1 |
| 동행 스포츠TV | 1 | 1 |
| 상명중역사샘 | 1 | 1 |
| 춘천스포츠클럽 | 1 | 1 |
| 옴니QUEEN | 1 | 1 |
| 경기외고 방송부 CHIME | 1 | 1 |
| KOVO | 1 | 1 |
| 대한하키협회 | 1 | 1 |
| 윤동준 농구 | 1 | 1 |

</details>

### 엘리트 고등부 — 32개 채널

```text
https://www.youtube.com/@KSSBF_TV
https://www.youtube.com/@GGD_BASKET
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@basket-lab
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%86%8D%EA%B5%AC%EB%8F%99%ED%98%B8%EC%9D%B8%EB%93%A4%EC%9D%98%EB%B0%A9
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@JUNWOOLEE515
https://www.youtube.com/@TV-lm7oq
https://www.youtube.com/@hsddunkyoutube9708
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EC%9D%B8%EC%83%9D%EA%B2%8C%EC%9E%84%EC%A0%80%EC%9E%A5%EC%86%8C
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EC%98%81%EC%83%81%EC%A7%91
https://www.youtube.com/@p.e.time-7731
https://www.youtube.com/@uoubasketkirin
https://www.youtube.com/@%EB%A7%A8%ED%88%AC%EB%A7%A8%ED%9B%84%EB%8B%88-v1v
https://www.youtube.com/@WKBL_official
https://www.youtube.com/@%EC%96%B4%EC%A9%8C%EB%8B%A4%EB%8B%A4%EB%91%A5%EB%A7%98syj
https://www.youtube.com/@%ED%95%98%EC%A0%95%ED%98%81%EC%95%84%EB%8B%88%EB%8B%A4
https://www.youtube.com/@%EC%86%A1%EC%9C%A0%EA%B7%BC-v3j
https://www.youtube.com/@knhba
https://www.youtube.com/@%EC%9D%B4%EC%A0%95%EC%B2%A0-h8r
https://www.youtube.com/@y_xvro
https://www.youtube.com/@kokoma_ho
https://www.youtube.com/@eju-r3p
https://www.youtube.com/@mopic_films
https://www.youtube.com/@%EA%B1%B4%EB%86%8D%EC%A6%90%EB%86%8D%ED%95%B4%EC%9A%94
https://www.youtube.com/@dkfxhdaos
https://www.youtube.com/@bnktv9784
https://www.youtube.com/@playingball-sh
https://www.youtube.com/@%EC%9C%A4%EC%84%9C%EC%A7%84-x2m
https://www.youtube.com/@Angsoomonyoutube
https://www.youtube.com/@KwonHJ.Basketball
https://www.youtube.com/@in-hu4rd
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 한국중고농구연맹 \| KSSBF | 78 | 167 |
| 경기도농구협회 | 17 | 39 |
| KBA Live | 12 | 241 |
| 농구연구소 B-LAB | 6 | 947 |
| 울산농구인의 방 | 6 | 144 |
| 이준희 | 3 | 128 |
| tony Lee | 3 | 38 |
| 🏀아아농TV🏀 | 3 | 20 |
| HSD DUNK Youtube | 3 | 13 |
| 농구인생 게임저장소 | 3 | 7 |
| 농구영상집 | 3 | 5 |
| P.E. TIME! 체육시간 | 3 | 3 |
| 울산대 기린배 농구대회 | 3 | 3 |
| 맨투맨후니 | 2 | 2 |
| 여농티비 | 2 | 2 |
| 어쩌다농구맘 | 1 | 4 |
| 세명고농구부 | 1 | 3 |
| 송유근 | 1 | 2 |
| KNHBA | 1 | 1 |
| 이정철 | 1 | 1 |
| 이연우 | 1 | 1 |
| 한승호 | 1 | 1 |
| eju | 1 | 1 |
| MOST pictures | 1 | 1 |
| 수삼촌 | 1 | 1 |
| 유타콩 | 1 | 1 |
| 썸 TV [부산은행 BNK 썸 여자프로농구단] | 1 | 1 |
| 김승현의 공놀이 | 1 | 1 |
| 윤서진 | 1 | 1 |
| 앵수몬 유튜브🏐 | 1 | 1 |
| 권혁준 바스켓볼 | 1 | 1 |
| 2in1 | 1 | 1 |

</details>

### 엘리트 대학부 — 14개 채널

```text
https://www.youtube.com/@KUSFSPORT_TV
https://www.youtube.com/@%EB%B0%B1%EB%A7%88%EB%A6%AC%EA%B7%B8%EB%86%8D%EA%B5%AC%EC%82%AC%EB%AC%B4%EA%B5%AD
https://www.youtube.com/@kubf1964
https://www.youtube.com/@basket-lab
https://www.youtube.com/@ABC-ee7py
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@mbcsports01
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%8C%80%EB%86%8D%EA%B5%AC%EB%B6%80
https://www.youtube.com/@%EC%9A%A9MingySPORTS
https://www.youtube.com/@soul-nw3zc
https://www.youtube.com/@ice_climberlee
https://www.youtube.com/@N_music250
https://www.youtube.com/@coachsabu
https://www.youtube.com/@HatsumK
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| KUSF SPORT | 99 | 102 |
| 충남대학교 백마리그 농구 사무국 | 18 | 18 |
| 한국대학농구연맹 | 12 | 12 |
| 농구연구소 B-LAB | 10 | 947 |
| 공주대학교 ABC | 5 | 5 |
| iTOP21sports | 3 | 99 |
| 스탐 | 3 | 3 |
| 울산대 농구부 | 2 | 2 |
| 용(Mingy) SPORTS | 2 | 2 |
| 한남대 농구부soul | 1 | 1 |
| 등반여신 | 1 | 1 |
| Norbert Sport Talk | 1 | 1 |
| 이형주교수의 농구학 | 1 | 1 |
| DavidKang56 | 1 | 1 |

</details>

### 동호회 — 136개 채널

```text
https://www.youtube.com/@BDRBASKET
https://www.youtube.com/@basket-lab
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%86%8D%EA%B5%AC%EB%8F%99%ED%98%B8%EC%9D%B8%EB%93%A4%EC%9D%98%EB%B0%A9
https://www.youtube.com/@TV-qy9mv
https://www.youtube.com/@kwbl9959
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@snp4037
https://www.youtube.com/@tvpmgsports
https://www.youtube.com/@%EC%95%88%EC%96%91%EA%B3%BC%EC%B2%9C%EA%B5%90%EC%9C%A1%EC%A7%80%EC%9B%90%EC%B2%AD
https://www.youtube.com/@%EC%9D%98%EC%A0%95%EB%B6%80%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@TV-lm7oq
https://www.youtube.com/@DaeguBasketballAssociation
https://www.youtube.com/@%EC%A4%91%EA%B5%AC%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@asportsstory
https://www.youtube.com/@snhappychange
https://www.youtube.com/@jeil_hs.1955
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@kwbf-official
https://www.youtube.com/@TV-ip9gb
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@basketball-life
https://www.youtube.com/@%EB%B9%84%EB%B2%95%EC%A0%84%EC%88%98
https://www.youtube.com/@busanbasketball
https://www.youtube.com/@%EB%8C%80%ED%95%9C%EC%A7%80%EC%A0%81%EC%9E%A5%EC%95%A0%EC%9D%B8%EB%86%8D%EA%B5%AC%ED%98%91
https://www.youtube.com/@%EC%A0%84%EC%A3%BC%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@%EC%97%BC%EB%94%B1%EC%9D%98%EB%86%8D%EA%B5%AC%EC%9D%BC%EA%B8%B0
https://www.youtube.com/@%EC%96%91%EC%A3%BC%ED%82%A4%EC%9B%80%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@Team_kck
https://www.youtube.com/@%EB%8B%AC%EC%84%9C%EA%B5%AC%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C-c4p
https://www.youtube.com/@TV-mq1se
https://www.youtube.com/@JUNWOOLEE515
https://www.youtube.com/@songpachangs
https://www.youtube.com/@ulsanmid
https://www.youtube.com/@%EC%95%84%EA%B8%B0%EC%99%80%EB%82%98-no.1
https://www.youtube.com/@%EA%B9%80%EB%8F%84%EC%9C%A4-t7x-w3t
https://www.youtube.com/@GY_Air
https://www.youtube.com/@%EB%B0%95%EC%A4%80%EB%AA%85-o4f
https://www.youtube.com/@shootingfit
https://www.youtube.com/@%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91-y5b
https://www.youtube.com/@kuanmagictv
https://www.youtube.com/@SuperTeammo
https://www.youtube.com/@kjej0906
https://www.youtube.com/@%ED%8D%BC%EC%8A%A4%ED%8A%B8%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@TV-jq4yw
https://www.youtube.com/@AUTOMONS
https://www.youtube.com/@am8042
https://www.youtube.com/@SKTPBB
https://www.youtube.com/@coachyoonno9
https://www.youtube.com/@JYPBT
https://www.youtube.com/@EUITTI
https://www.youtube.com/@sminbaee
https://www.youtube.com/@%EB%8F%99%ED%98%84%ED%8B%B0%EC%B3%90
https://www.youtube.com/@%EA%B0%95%EC%A7%81%EC%A7%84
https://www.youtube.com/@COMMON_BB
https://www.youtube.com/@TV-if6yx
https://www.youtube.com/@%EB%A9%80%ED%8B%B0%ED%94%8C72
https://www.youtube.com/@%EA%B3%A4%EC%A7%80%ED%8B%B0%EB%B9%84
https://www.youtube.com/@jokkang1811
https://www.youtube.com/@%EC%88%98%EC%9B%90%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@pocheon_storm_basketball
https://www.youtube.com/@kh3211
https://www.youtube.com/@real_basketball_jeju
https://www.youtube.com/@lawmance2012
https://www.youtube.com/@%EB%B2%88%EC%95%84%EC%9B%83%EB%86%8D%EA%B5%AC%ED%8C%80
https://www.youtube.com/@gogobowling
https://www.youtube.com/@basket_man11
https://www.youtube.com/@wjk2
https://www.youtube.com/@%EC%BD%94%EC%8A%A4%EC%BD%94%EC%8A%A4%EB%AA%A8-exp24
https://www.youtube.com/@cspeptv
https://www.youtube.com/@%EC%9D%B4%EB%B0%B1%EC%9D%B4%EC%98%81%ED%8A%9C%EB%B8%8C
https://www.youtube.com/@seungha-745
https://www.youtube.com/@%ED%95%9C%EC%8A%A4%ED%8C%B8-r6o
https://www.youtube.com/@cjplayertv
https://www.youtube.com/@AAB_official_kr
https://www.youtube.com/@%EC%9D%B4%ED%98%84%EC%A3%BC-x5q3b
https://www.youtube.com/@GUMA-we3nt
https://www.youtube.com/@inacrew6676
https://www.youtube.com/@%EC%86%90%EB%81%9D%EA%B0%90%EA%B0%81
https://www.youtube.com/@teamokay2892
https://www.youtube.com/@%EC%B2%B4%EC%9C%A1%EB%8C%80%EC%9E%A5
https://www.youtube.com/@%ED%95%98%EC%B2%AD%EB%86%8D%EA%B5%AC%EC%9A%B1%EB%B3%91%EC%9E%A5
https://www.youtube.com/@%ED%94%BD%ED%81%AC%EB%A1%A4
https://www.youtube.com/@%EC%A1%B0%EC%A7%84%EC%A4%80-k6m
https://www.youtube.com/@%EC%98%A4%EC%9D%B4%EC%8B%9C%EC%98%881
https://www.youtube.com/@%EC%AD%88%EB%8B%88%EB%B9%84%EB%B2%84
https://www.youtube.com/@minsikssense2205
https://www.youtube.com/@seoul36hs
https://www.youtube.com/@cider1234
https://www.youtube.com/@drobj1197
https://www.youtube.com/@parkstar_7
https://www.youtube.com/@KOREAN_INFORMATIONS
https://www.youtube.com/@%EC%95%A4%EB%93%9C%EA%B2%8C%EC%9E%84%EB%86%8D%EA%B5%AC
https://www.youtube.com/@%EA%B5%AC%EC%97%89%EB%86%8D%EA%B5%AC%EC%84%B1%EC%9E%A5%EA%B8%B0
https://www.youtube.com/@isportstv
https://www.youtube.com/@%EA%B3%A0%EB%A0%B9%EA%B5%B0%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C-k5u
https://www.youtube.com/@uucmbeast5017
https://www.youtube.com/@%EC%88%98%EC%84%B1%EA%B5%AC%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@%EC%B2%B4%EC%9C%A1%EB%8F%99%EC%9A%B0%EC%8C%A4
https://www.youtube.com/@%EC%9C%A1%EB%B3%B5%ED%9E%88
https://www.youtube.com/@%EA%B3%B5%EB%A7%8C%EC%9E%88%EC%9C%BC%EB%A9%B4
https://www.youtube.com/@onairsub
https://www.youtube.com/@%EC%9E%AC%ED%9D%AC%EC%A0%95-k8n
https://www.youtube.com/@mss6385
https://www.youtube.com/@jomyungelight
https://www.youtube.com/@SOLID_24
https://www.youtube.com/@sonsbasketball
https://www.youtube.com/@cnu.sportsclub.basketball.2024
https://www.youtube.com/@%EC%A7%84%EC%B2%9C%EB%86%8D%EA%B5%AC%EB%8F%99%ED%98%B8%ED%9A%8C
https://www.youtube.com/@gp_trap9297
https://www.youtube.com/@%EC%97%90%EC%96%B4%EC%A7%80%EB%8B%88-i9m
https://www.youtube.com/@CBBA2025
https://www.youtube.com/@setpbackjangin
https://www.youtube.com/@pd_kimhyunjoong
https://www.youtube.com/@%EC%8B%A0%EB%AA%A9%EA%B3%A0%EB%B0%B0%EA%B5%AC%EB%B6%80
https://www.youtube.com/@VIDEOTAPE_PICKUP
https://www.youtube.com/@%EA%B9%80%EA%B2%BD%ED%97%8C-c8p
https://www.youtube.com/@%EC%88%98%EB%9E%AD%EC%9D%B4%EB%94%94%EB%94%A4%EB%8F%8C
https://www.youtube.com/@%EC%9C%A0%EC%86%8C%EB%A7%9D-w1i
https://www.youtube.com/@_basketchoi5795
https://www.youtube.com/@SOULBASKETBALLTEAM
https://www.youtube.com/@ju9853
https://www.youtube.com/@%EC%8B%9C%EA%B7%B8%EB%84%90%EB%86%8D%EA%B5%AC%EB%A6%AC%EA%B7%B8
https://www.youtube.com/@chkimyong
https://www.youtube.com/@%EB%8C%80%EC%A0%84%EA%B4%91%EC%97%AD%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@%ED%81%B4%EB%9F%AC%EC%B9%98%ED%83%80%EC%9E%84-x9e
https://www.youtube.com/@woohyunlee4801
https://www.youtube.com/@%EC%B9%B4%EC%9D%B4%EB%A6%AC-q9l
https://www.youtube.com/@%EC%82%AC%EB%83%A5%ED%95%98%EB%8A%94%EC%82%B0%EC%96%91
https://www.youtube.com/@%EC%9D%B4%EC%A4%80%EA%B1%B8-x1r
https://www.youtube.com/@%EC%88%9C%EA%B4%91%ED%8C%A8%EB%B0%80%EB%A6%AC_%EB%B0%B0%EA%B5%AC
https://www.youtube.com/@sba0505
https://www.youtube.com/@MOKPO_HANA
https://www.youtube.com/@%EA%B4%91%EC%A3%BC%EB%AC%B8%EC%A0%95%EB%B0%B0%EA%B5%AC%ED%81%B4%EB%9F%BD
https://www.youtube.com/@%EC%96%91%EC%84%B8%EB%B0%94%EB%A6%AC%EC%9D%98%EB%86%8D%EA%B5%AC%EC%98%81%EC%83%81
https://www.youtube.com/@DGZ-eo7dp
https://www.youtube.com/@r7vc475
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| [BDR]동아리농구방 | 300 | 630 |
| 농구연구소 B-LAB | 271 | 947 |
| 울산농구인의 방 | 83 | 144 |
| 득점왕TV  김포SK 검단 엘리트 농구교실 | 29 | 88 |
| 한국휠체어농구연맹 TV | 24 | 24 |
| KBA Live | 23 | 241 |
| SNP 네트워크 | 19 | 20 |
| PMGSPORTS | 18 | 18 |
| 안양과천교육지원청 | 17 | 17 |
| 의정부시농구협회 | 15 | 41 |
| 🏀아아농TV🏀 | 15 | 20 |
| Daegu Basketball Association | 12 | 15 |
| 중구농구협회 | 12 | 12 |
| A Sports Story | 11 | 11 |
| 상록장복 | 9 | 9 |
| 제주제일고등학교 청룡컵 | 9 | 9 |
| iTOP21sports | 8 | 99 |
| 대한장애인농구협회 | 8 | 10 |
| 부산농구TV | 7 | 7 |
| 이준희 | 6 | 128 |
| 매거진농구인생 | 6 | 9 |
| 비법전수 | 6 | 7 |
| 부산광역시농구협회 | 6 | 7 |
| 대한지적장애인농구협회 | 6 | 6 |
| 전주시농구협회 | 6 | 6 |
| 염딱의 농구일기 | 6 | 6 |
| 정관장 x 양주 키움 농구교실 | 5 | 43 |
| Team KCK | 5 | 38 |
| 달서구농구협회 | 5 | 5 |
| 팀파이브바스켓볼TV | 4 | 46 |
| tony Lee | 4 | 38 |
| 송파창스 | 4 | 33 |
| 울산엠아이디농구단 | 4 | 29 |
| 아기와나 | 4 | 11 |
| 김도윤 농구영상🏀 | 4 | 11 |
| 광양 에어 | 4 | 4 |
| 박준명 | 4 | 4 |
| 슈팅핏, 스포츠의 즐거움 | 4 | 4 |
| 서울특별시 농구협회 | 3 | 27 |
| Kuanmagic TV | 3 | 9 |
| SuperTeammo | 3 | 6 |
| 후현하_농라벨🏀 | 3 | 6 |
| 퍼스트농구교실 | 3 | 4 |
| TV야농 | 3 | 3 |
| 현대모비스 농구동호회 | 3 | 3 |
| AM아마추어매니저 | 3 | 3 |
| SK_Turningpoint Basketball | 2 | 5 |
| Coach Yoon | 2 | 4 |
| JYPBT | 2 | 3 |
| 의띠 | 2 | 3 |
| 수민배 | 2 | 3 |
| 동현쌤 | 2 | 3 |
| 강직진 | 2 | 2 |
| 대전.세종 BB TEAM C'MON(커몬) | 2 | 2 |
| TV부경농 | 2 | 2 |
| 멀티플72 | 2 | 2 |
| 곤지티비 | 2 | 2 |
| 농구알려주는남자_조효현 | 2 | 2 |
| 수원시농구협회 | 2 | 2 |
| pocheon_storm_basketball | 2 | 2 |
| Kh | 2 | 2 |
| RealBasketball | 2 | 2 |
| 법조인 농구대회 | 2 | 2 |
| 번아웃농구팀 | 2 | 2 |
| 고고볼링(GoGoBowling) | 2 | 2 |
| TwO 윤이네 | 2 | 2 |
| WJ K | 2 | 2 |
| 코스모스 | 2 | 2 |
| 학교체육진흥회 | 1 | 3 |
| 이백이(영튜브) | 1 | 2 |
| SEUNG HA | 1 | 2 |
| 한스팸 | 1 | 2 |
| TEAM PLAYER TV - 청주 플레이어 농구팀 | 1 | 1 |
| AAB | 1 | 1 |
| 이현주 | 1 | 1 |
| 구마GUMA | 1 | 1 |
| 최낙훈INACREW농구 | 1 | 1 |
| 손끝감각 | 1 | 1 |
| TeamOkay | 1 | 1 |
| 체육대장 | 1 | 1 |
| 하청농구 욱병장 | 1 | 1 |
| 픽크롤 | 1 | 1 |
| 조진준 | 1 | 1 |
| 오이시예 | 1 | 1 |
| 쭈니비버 | 1 | 1 |
| MINSIK's SENSE | 1 | 1 |
| 서울삼육고등학교 SEOUL SAHMYOOK(구리) | 1 | 1 |
| 사이다킴 | 1 | 1 |
| 닥터 오비제이 DR OBJ | 1 | 1 |
| 박민수 PARKSTAR | 1 | 1 |
| TV홍익인간 | 1 | 1 |
| 앤드게임농구 | 1 | 1 |
| 김규형 | 1 | 1 |
| 아이스포츠티비isportstv | 1 | 1 |
| 고령군농구협회 | 1 | 1 |
| UUCM Beast | 1 | 1 |
| 수성구농구협회 | 1 | 1 |
| 체육 동우쌤 | 1 | 1 |
| 육복히 | 1 | 1 |
| Lee | 1 | 1 |
| 서울대학교 방송 SUB | 1 | 1 |
| 재희 정 | 1 | 1 |
| MS S | 1 | 1 |
| jomyungelight | 1 | 1 |
| 요비코비농구 | 1 | 1 |
| Son's basketball | 1 | 1 |
| 충남대학교 스포츠클럽 백마리그 농구 사무국 | 1 | 1 |
| 진천농구동호회 | 1 | 1 |
| 가평농구팀 트랩 GP_TRAP | 1 | 1 |
| 에어지니 | 1 | 1 |
| 충청북도농구협회 | 1 | 1 |
| Step Back 장인 | 1 | 1 |
| PD 김현중 | 1 | 1 |
| 신목고 배구부 | 1 | 1 |
| 비디오테이프 | 1 | 1 |
| 김경헌 | 1 | 1 |
| 수랭이디딤돌 | 1 | 1 |
| 유소망 | 1 | 1 |
| _Basket Choi | 1 | 1 |
| SOUL 농구 | 1 | 1 |
| 케이비씨Ju | 1 | 1 |
| 시그널농구리그 (시그널농구리그) | 1 | 1 |
| CH_KIM | 1 | 1 |
| 대전광역시농구협회 | 1 | 1 |
| 클러치타임 | 1 | 1 |
| woo hyun lee | 1 | 1 |
| 카이리 | 1 | 1 |
| 사냥하는산양 | 1 | 1 |
| 이준걸 | 1 | 1 |
| 순광패밀리 | 1 | 1 |
| Byul | 1 | 1 |
| 목포하나클럽 | 1 | 1 |
| 광주 문정배구클럽 | 1 | 1 |
| 양세바리의 농구 영상 | 1 | 1 |
| DGZ & JB 배구시합영상 | 1 | 1 |
| R7 VC배정남 (volleyball club) | 1 | 1 |

</details>

### 3x3 — 88개 채널

```text
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@ulsanmid
https://www.youtube.com/@%ED%95%B4%EC%B0%AC%EB%86%8D%EA%B5%AC
https://www.youtube.com/@ssipsagi_duo
https://www.youtube.com/@%EB%93%9C%EB%93%9C%EB%93%9C-y8k
https://www.youtube.com/@daechi_08_basketball
https://www.youtube.com/@%EB%8C%80%EC%A0%84%ED%97%88%EC%88%98%ED%8C%90%EB%8F%85%EA%B8%B0
https://www.youtube.com/@%EA%B9%80%ED%83%9C%ED%98%95-l4g4l
https://www.youtube.com/@%EA%B2%BD%EB%B6%81%ED%95%AD%EA%B3%B5%EA%B3%A0%EB%86%8D%EA%B5%AC%EB%B6%80
https://www.youtube.com/@%ED%99%A9%EC%9A%B0%EB%B9%88-YouTube
https://www.youtube.com/@kobatv1925
https://www.youtube.com/@jivvanx
https://www.youtube.com/@HoopBeatsTV
https://www.youtube.com/@%EC%96%91%EC%A3%BC%ED%82%A4%EC%9B%80%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@%EC%95%84%EA%B8%B0%EC%99%80%EB%82%98-no.1
https://www.youtube.com/@%EA%B9%80%EC%A0%95%EB%85%84%ED%85%8C%ED%81%AC%EB%8B%88%EC%BB%AC%ED%82%B4
https://www.youtube.com/@Ajou_MZR
https://www.youtube.com/@user-lshbasketball
https://www.youtube.com/@KWANGHOONCHANG-e4v
https://www.youtube.com/@twelvemedia
https://www.youtube.com/@%EC%82%AC%EC%9A%A9%EC%9E%90-g2s
https://www.youtube.com/@user-bangga_shoot
https://www.youtube.com/@%EC%84%B1%EB%AF%BC-q1s
https://www.youtube.com/@acecjs00
https://www.youtube.com/@Routine91
https://www.youtube.com/@%EC%B0%AC%ED%98%B8%EC%9D%98%EB%86%8D%EA%B5%AC
https://www.youtube.com/@team6basketball595
https://www.youtube.com/@3X3NSB
https://www.youtube.com/@%ED%8C%85%EC%BB%A4%EB%B2%A8-e1b
https://www.youtube.com/@ktpec8150
https://www.youtube.com/@kxo3x346
https://www.youtube.com/@yuxnsk.e
https://www.youtube.com/@%EC%A0%84%EB%82%A8%EC%95%84%EC%9D%B4%EB%93%A4
https://www.youtube.com/@%EA%B9%80%EB%8F%84%EC%9C%A4-t7x-w3t
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EC%9D%B8%EC%83%9D%EA%B2%8C%EC%9E%84%EC%A0%80%EC%9E%A5%EC%86%8C
https://www.youtube.com/@phe865
https://www.youtube.com/@lunexor-o2g
https://www.youtube.com/@HIMCOACH50
https://www.youtube.com/@NSB23
https://www.youtube.com/@FIBA3x3
https://www.youtube.com/@player_yoon07
https://www.youtube.com/@hbc6096
https://www.youtube.com/@%EB%8F%99%ED%83%84LGSAKERS09
https://www.youtube.com/@whitecut2
https://www.youtube.com/@bball_in_love
https://www.youtube.com/@seongbukyouthcenter
https://www.youtube.com/@Korea_No.1_Basketball_Magazine
https://www.youtube.com/@TheOrangedad
https://www.youtube.com/@%EC%96%91%EC%A0%84%EC%A7%B1
https://www.youtube.com/@%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C%EA%B0%95%EB%8F%99%EC%86%A1-d3n
https://www.youtube.com/@%EA%B4%80%EC%82%B0%EB%98%98%EB%98%98%EC%9D%B4-seongsa
https://www.youtube.com/@%ED%94%8C%EB%A0%89%EC%8A%A4%EC%9D%BC%EC%82%B0%EA%B5%90%EC%9C%A1%EC%9B%90
https://www.youtube.com/@%EC%8B%AC%EC%8B%AC%ED%95%9C%EC%82%AC%EB%9E%8C-g5g
https://www.youtube.com/@%EB%94%B0%EC%BD%9424
https://www.youtube.com/@3x3cepheus34
https://www.youtube.com/@dreamshake2392
https://www.youtube.com/@jaylee7635
https://www.youtube.com/@bong__curry
https://www.youtube.com/@%EC%84%9D%EC%98%81%EB%86%8D%EA%B5%AC
https://www.youtube.com/@%EA%B9%80%EC%9A%A9-e4z
https://www.youtube.com/@allforone37
https://www.youtube.com/@ssamchoding8451
https://www.youtube.com/@Mygumi_best
https://www.youtube.com/@%EC%BC%81%EC%8F%98%ED%8B%B0%EB%B9%84
https://www.youtube.com/@TV-pq5rh
https://www.youtube.com/@breeze77777
https://www.youtube.com/@basketball-o2l
https://www.youtube.com/@bounce_news
https://www.youtube.com/@smh_pe88
https://www.youtube.com/@mear.basketball
https://www.youtube.com/@%EC%95%88%EC%97%AC%EC%82%AC%EB%B8%8C%EC%9D%B4%EB%A1%9C%EA%B7%B8
https://www.youtube.com/@bros9827
https://www.youtube.com/@rio_heim
https://www.youtube.com/@guil_basket
https://www.youtube.com/@YushinChoBasketballlife
https://www.youtube.com/@%EC%99%95%EC%83%81%ED%98%84
https://www.youtube.com/@LGsakers
https://www.youtube.com/@TEAMFLASH-e5d
https://www.youtube.com/@%EB%B6%88%EB%82%99%EC%8B%AC%ED%8C%90
https://www.youtube.com/@firstbasketball6558
https://www.youtube.com/@%ED%95%98%EC%9B%85%EB%B9%88-x8f
https://www.youtube.com/@10%EB%A5%98%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@eunjung_s2
https://www.youtube.com/@NongTTe-Basketball
https://www.youtube.com/@hot_junhyuk
https://www.youtube.com/@leesy0527
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 이준희 | 48 | 128 |
| iTOP21sports | 31 | 99 |
| KBA Live | 23 | 241 |
| 울산엠아이디농구단 | 13 | 29 |
| 해찬농구 | 12 | 13 |
| OGEUM | 12 | 12 |
| 드드드 | 10 | 10 |
| 농구왕 브이로그 | 9 | 9 |
| 대전 허수판독기 | 9 | 9 |
| 김태형 | 8 | 11 |
| 경북항공고등학교 농구부 | 8 | 8 |
| 황우빈-YouTube | 7 | 9 |
| 코바티비 | 7 | 9 |
| 지완농구 | 7 | 7 |
| HoopBeats | 6 | 52 |
| 정관장 x 양주 키움 농구교실 | 6 | 43 |
| 아기와나 | 6 | 11 |
| 김정년 테크니컬킴 | 6 | 6 |
| MZR_official | 6 | 6 |
| 이시현 | 6 | 6 |
| KWANGHOON CHANG | 6 | 6 |
| 트웰브미디어 | 5 | 17 |
| 히로 | 5 | 7 |
| (방가샷bangga_shoot) | 5 | 5 |
| 성민 | 5 | 5 |
| 최진산 | 5 | 5 |
| 루틴 | 4 | 36 |
| 찬호의농구 | 4 | 34 |
| Team6 Basketball 팀식스 중3 | 4 | 23 |
| NSB 농심카페 3X3 농구 대회 | 4 | 9 |
| 팅커벨 | 4 | 6 |
| 용인KT소닉붐주니어 | 4 | 6 |
| KXO 3x3 | 4 | 5 |
| 이윤석그는감히전설이라고할수있나? | 4 | 4 |
| 전남아이들 | 4 | 4 |
| 김도윤 농구영상🏀 | 3 | 11 |
| 농구인생 게임저장소 | 3 | 7 |
| PHE | 3 | 4 |
| lunexor | 3 | 3 |
| HIM COACH 50 | 3 | 3 |
| 농구는 심장으로 (NSB 농심카페) 배우람 | 3 | 3 |
| FIBA3x3 - The 3x3 Basketball Channel | 3 | 3 |
| 윤선수🏀 | 3 | 3 |
| 백호TV | 3 | 3 |
| 동탄 LG SAKERS 09 | 3 | 3 |
| 농구천재 | 3 | 3 |
| 뽈인러브 | 2 | 5 |
| 시립성북청소년센터 | 2 | 4 |
| JUMPBALL | 2 | 3 |
| 즐농일지 | 2 | 2 |
| 양전짱 | 2 | 2 |
| 서울특별시강동송파교육지원청 | 2 | 2 |
| 관산똘똘이 | 1 | 2 |
| 플렉스체대입시 일산교육원 | 1 | 2 |
| 심심한사람 | 1 | 1 |
| 따코24 | 1 | 1 |
| 3X3 Cepheus | 1 | 1 |
| Dreamshake | 1 | 1 |
| Jay Lee | 1 | 1 |
| 김봉준 | 1 | 1 |
| 석영 | 1 | 1 |
| director_K | 1 | 1 |
| 대한민국 농구중심 익산! | 1 | 1 |
| ssam choding | 1 | 1 |
| 마이구미TV | 1 | 1 |
| 켁쏘티비 | 1 | 1 |
| 농구곰T V | 1 | 1 |
| BREEZE브리즈 | 1 | 1 |
| basketball | 1 | 1 |
| BOUNCE NEWS | 1 | 1 |
| 피지컬e | 1 | 1 |
| 미어 바스켓볼 MEAR BASKETBALL | 1 | 1 |
| 안여사브이로그 | 1 | 1 |
| 김지훈 | 1 | 1 |
| Rio | 1 | 1 |
| 퉁퉁퉁-Youtube | 1 | 1 |
| Yushin Cho | 1 | 1 |
| 강릉 🏀농구 바몬즈(구 왕상현) | 1 | 1 |
| LGsakers | 1 | 1 |
| WE FLASH | 1 | 1 |
| 불낙심판 | 1 | 1 |
| FIRST BASKETBALL[거창스포츠클럽] | 1 | 1 |
| Jumbo basketball | 1 | 1 |
| 10류 스포츠 | 1 | 1 |
| 은정 [Eunjung YouTube] | 1 | 1 |
| 농구분석가 농떼르만 [김진용] | 1 | 1 |
| 한준혁 | 1 | 1 |
| 슬기로운학교생활 | 1 | 1 |

</details>

### 묶음 목록

### 유소년 통합 (U8~U18) — 194개 채널

```text
https://www.youtube.com/@basket-lab
https://www.youtube.com/@BDRBASKET
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@%EC%95%84%EC%9D%B4%EB%A0%88%EC%BD%94%EB%93%9C
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@TV-qy9mv
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%86%8D%EA%B5%AC%EB%8F%99%ED%98%B8%EC%9D%B8%EB%93%A4%EC%9D%98%EB%B0%A9
https://www.youtube.com/@HoopBeatsTV
https://www.youtube.com/@TV-mq1se
https://www.youtube.com/@%ED%96%89%EB%B3%B5%EB%B0%94%EC%9D%B4%EB%9F%AC%EC%8A%A4-n2y
https://www.youtube.com/@Team_kck
https://www.youtube.com/@%EA%B5%AC%EB%A6%AC%EB%A6%AC%EC%96%BC%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@%EC%96%91%EC%A3%BC%ED%82%A4%EC%9B%80%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@Routine91
https://www.youtube.com/@JUNWOOLEE515
https://www.youtube.com/@%EC%B0%AC%ED%98%B8%EC%9D%98%EB%86%8D%EA%B5%AC
https://www.youtube.com/@hr_215
https://www.youtube.com/@songpachangs
https://www.youtube.com/@i-league6904
https://www.youtube.com/@%EC%9D%98%EC%A0%95%EB%B6%80%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@%ED%95%8D%EC%AA%BC
https://www.youtube.com/@gmcty321
https://www.youtube.com/@%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91-y5b
https://www.youtube.com/@%EC%9A%B0%EC%95%84%EB%9E%98%ED%98%95%EC%A0%9C
https://www.youtube.com/@team6basketball595
https://www.youtube.com/@%EC%A0%84%EC%A3%BC%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD%EB%86%8D%EA%B5%AC%ED%8C%80
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EB%9E%91%EB%86%80%EC%9E%90
https://www.youtube.com/@JIHOO.NO5
https://www.youtube.com/@%EA%B2%9C%EB%8F%8C%EB%A6%AC-e4q
https://www.youtube.com/@%EC%A0%84%EC%A3%BCJJ
https://www.youtube.com/@%EA%B9%80%EB%B3%91%ED%95%84-n1s
https://www.youtube.com/@B.I.Y9
https://www.youtube.com/@onkbl
https://www.youtube.com/@saylove1130
https://www.youtube.com/@%EC%9D%B8%EB%82%A8%ED%95%B4%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@twelvemedia
https://www.youtube.com/@%ED%9B%84%EC%95%84%EC%9C%A02865
https://www.youtube.com/@team6basketball3
https://www.youtube.com/@ulsanmid
https://www.youtube.com/@%EC%A7%80%ED%98%95%EB%86%8D%EA%B5%AC%EA%B8%B0%EB%A1%9D
https://www.youtube.com/@%EC%86%90%EB%AF%BC%EC%9A%B0-m8o
https://www.youtube.com/@%EC%9A%B0%EC%95%84%ED%95%9C%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@s_yoonje
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EC%B4%88%EB%93%B1%EB%86%8D%EA%B5%AC%EC%97%B0%EB%A7%B9
https://www.youtube.com/@ygseo99
https://www.youtube.com/@kjh33718
https://www.youtube.com/@treecode
https://www.youtube.com/@sarangsports
https://www.youtube.com/@hyepooh
https://www.youtube.com/@sonofbasketball
https://www.youtube.com/@%EB%AA%A8%EB%AA%A8%EC%83%A4%EB%84%AC
https://www.youtube.com/@eunsoulmate
https://www.youtube.com/@%EA%B9%80%EC%88%98%EB%AF%BC-i7f5n
https://www.youtube.com/@%EC%A0%84%EC%A3%BC%ED%98%B8%EC%84%B1%EC%A4%91_%EB%86%8D%EA%B5%AC%EB%B6%80
https://www.youtube.com/@%EC%9C%A0%EC%A4%80%EC%9A%A9-i2k
https://www.youtube.com/@jiwanhoops
https://www.youtube.com/@SPORTSBQ
https://www.youtube.com/@yh_movie
https://www.youtube.com/@lsb415
https://www.youtube.com/@ktyky22
https://www.youtube.com/@beatmonster22
https://www.youtube.com/@%EC%95%88%EC%82%B0TOPbasketball
https://www.youtube.com/@%EA%B9%80%EC%9A%A9%EC%88%98-q2j
https://www.youtube.com/@%ED%81%B4%EB%9F%AC%EC%B9%98%ED%83%80%EC%9E%84%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@jhlim9015
https://www.youtube.com/@No.5%EC%98%A4%EC%A3%BC%EC%9B%90
https://www.youtube.com/@%EA%B9%80%ED%8F%AC%EC%86%8C%EB%85%B8%EB%86%8D%EA%B5%AC%ED%8B%B0%EB%B9%84
https://www.youtube.com/@%EA%B9%80%EB%8F%84%EC%9C%A4-t7x-w3t
https://www.youtube.com/@donghasoccer
https://www.youtube.com/@LegendaryMasterma
https://www.youtube.com/@Yenooh
https://www.youtube.com/@GEOCHANG_BASKETBALL
https://www.youtube.com/@no.fiftyfive
https://www.youtube.com/@lklklk2410
https://www.youtube.com/@basket-ball-f1k
https://www.youtube.com/@hwashin83
https://www.youtube.com/@RAEYONG
https://www.youtube.com/@hankibumbasketball
https://www.youtube.com/@basket_clutchs
https://www.youtube.com/@DaeguBasketballAssociation
https://www.youtube.com/@3X3NSB
https://www.youtube.com/@kuanmagictv
https://www.youtube.com/@SuperTeammo
https://www.youtube.com/@kjej0906
https://www.youtube.com/@%EB%B0%B0%ED%99%8D%EA%B7%9C-p3d
https://www.youtube.com/@GimpoHoopstar
https://www.youtube.com/@%EB%A6%AC%EC%96%BC%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@jby1sport
https://www.youtube.com/@DIT%EB%86%8D%EA%B5%AC
https://www.youtube.com/@story8514
https://www.youtube.com/@liveonmedia01
https://www.youtube.com/@%EC%9E%A5%EC%B1%84%EC%9B%90-b1k
https://www.youtube.com/@%EA%B3%A0%EC%B0%BD%EA%B3%A0%EB%93%B1%ED%95%99%EA%B5%90
https://www.youtube.com/@JBS_LONGSWORD
https://www.youtube.com/@%EA%B9%80%EC%A0%95%ED%98%B8-k4m
https://www.youtube.com/@mr.kyleso2688
https://www.youtube.com/@GTO_Yoon
https://www.youtube.com/@%EC%96%B4%EC%A9%8C%EB%8B%A4%EB%8B%A4%EB%91%A5%EB%A7%98syj
https://www.youtube.com/@%EA%B0%80%EB%9E%98%EB%96%A1%EB%88%84%EB%82%98
https://www.youtube.com/@mrkemi99
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EC%82%BC%ED%98%95%EC%A0%9C
https://www.youtube.com/@%EB%B6%88%EC%82%AC%EC%8B%A0%EC%B6%95%EB%B3%B5%EC%9D%98%EC%A7%80%ED%8C%A1%EC%9D%B4
https://www.youtube.com/@JNG%EA%B2%BD%EA%B8%B0%EC%98%81%EC%83%81
https://www.youtube.com/@%EB%B9%B5%EA%B6%8C-jyk
https://www.youtube.com/@chanTV-l7w
https://www.youtube.com/@chaemin8902
https://www.youtube.com/@%ED%8C%8C%EC%A3%BC%EC%8D%AC%EB%8D%94%EC%8A%A4
https://www.youtube.com/@%ED%95%9C%EC%A4%80-d9p
https://www.youtube.com/@j123pd
https://www.youtube.com/@basketbeater0505
https://www.youtube.com/@%EC%A0%84%EB%9D%BC%EC%A4%91%EB%86%8D%EA%B5%AC%EB%B6%80
https://www.youtube.com/@%ED%8F%AC%EB%B9%84%EC%8A%A4%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD
https://www.youtube.com/@kwangheelee4820
https://www.youtube.com/@%ED%83%9C%ED%83%9C%EA%B8%B0-e1e
https://www.youtube.com/@leedragon6543
https://www.youtube.com/@WKBL_GIRLS
https://www.youtube.com/@rmusashi37
https://www.youtube.com/@bingoman123
https://www.youtube.com/@cotion61
https://www.youtube.com/@dadandson1668
https://www.youtube.com/@%ED%8A%BC%ED%8A%BC%ED%95%9CJnJ
https://www.youtube.com/@tiranium1
https://www.youtube.com/@%EB%A6%AC%ED%8B%80%EC%BB%A4%EB%A6%AC%ED%95%98%EB%9E%91LittleCurryH
https://www.youtube.com/@bbquicktv
https://www.youtube.com/@%EC%86%A1%EC%8A%B9%EC%9C%A4-s5u
https://www.youtube.com/@spirit2363
https://www.youtube.com/@high_p_sports
https://www.youtube.com/@ehyungpark1195
https://www.youtube.com/@mkkon76
https://www.youtube.com/@joshua-gv9qe
https://www.youtube.com/@skillfactoryjunior
https://www.youtube.com/@%EB%8D%94%EA%B7%B8%EB%A6%BFBornin2013
https://www.youtube.com/@%EC%86%8C%EC%86%8C%EC%9E%90%EB%A7%A4%EC%95%84%EB%B9%A0
https://www.youtube.com/@%EA%B9%80%EC%86%8C%ED%9D%AC-i8z8c
https://www.youtube.com/@%EC%A0%95%EC%9D%80%EC%A3%BC-c8f
https://www.youtube.com/@seunghoonlee84
https://www.youtube.com/@ryankang7858
https://www.youtube.com/@sjkim0514
https://www.youtube.com/@MJ-xk7fz
https://www.youtube.com/@%EC%95%84%EC%82%BC%EC%8D%AC
https://www.youtube.com/@hohyunsiga
https://www.youtube.com/@pcshand2
https://www.youtube.com/@s.jhwang7316
https://www.youtube.com/@hopper.junwoo
https://www.youtube.com/@SUBUSUSPORTS
https://www.youtube.com/@mujubasketball
https://www.youtube.com/@Ha_lee16
https://www.youtube.com/@basbasbasket
https://www.youtube.com/@gym8908
https://www.youtube.com/@JihwanBasket5512
https://www.youtube.com/@%EB%8F%99%EB%8F%99%ED%8C%9Cd
https://www.youtube.com/@%EB%B0%95%EC%84%B8%EB%AF%BC-z7y
https://www.youtube.com/@BOGYEOM_DREAM
https://www.youtube.com/@%EB%B9%84%EB%B9%84%EB%86%8D%EA%B5%AC%ED%81%B4%EB%9F%BD
https://www.youtube.com/@JoosunghanTV
https://www.youtube.com/@%EC%9C%A0%EC%9D%BC%EC%83%81
https://www.youtube.com/@foru0817
https://www.youtube.com/@Minjae1010
https://www.youtube.com/@daniel0912-h9o
https://www.youtube.com/@%EB%86%8D%EB%B2%88%EA%B8%B0%EC%98%A8%EB%8B%A4
https://www.youtube.com/@SB_basketball
https://www.youtube.com/@JBLC_No77
https://www.youtube.com/@%EB%B0%95%EC%B0%AC%EC%98%81-d5v
https://www.youtube.com/@%EC%97%B4%EC%A0%95%EB%82%AB%EB%9D%B5
https://www.youtube.com/@cat_zzorkko
https://www.youtube.com/@youthpick-young
https://www.youtube.com/@gyunamchoi
https://www.youtube.com/@SNHS_COSMOS
https://www.youtube.com/@kdyyyyyyyyyyy
https://www.youtube.com/@AllThatBasket
https://www.youtube.com/@sportsclassic
https://www.youtube.com/@knightsSK
https://www.youtube.com/@dunkbubutv
https://www.youtube.com/@upsports_gusung
https://www.youtube.com/@%EB%86%8D%EA%B5%AC-x3p
https://www.youtube.com/@%EB%AF%B8%EB%A5%B4%EB%84%A4%EB%86%8D%EA%B5%AC%EA%B8%B0%EB%A1%9D
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EB%86%8D%EA%B5%AC%EB%B0%9C%EC%A0%84%EC%97%B0%EA%B5%AC%EC%86%8C
https://www.youtube.com/@%EC%A7%80%EB%95%A1%EC%A7%80%EB%95%A1
https://www.youtube.com/@%EC%A0%9C%EC%B2%9C%EC%82%AC%ED%9A%8C%EC%9D%B8%EC%95%BC%EA%B5%AC
https://www.youtube.com/@%EC%96%91%EA%B5%AC%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@%EC%B0%A8%ED%98%84%EB%8D%95-f1l
https://www.youtube.com/@SSAteamsirius
https://www.youtube.com/@ddefc29th
https://www.youtube.com/@futbolZzanny
https://www.youtube.com/@fcu1047
https://www.youtube.com/@team6fc829
https://www.youtube.com/@SSA-dm3cl
https://www.youtube.com/@%ED%95%98%EC%96%80%EA%B7%B8%EB%A6%BC%EC%9E%90-q7p
https://www.youtube.com/@%EC%82%AC%EC%BB%A4%ED%81%B4%EB%9F%BD%EC%9D%98%EC%99%95%EC%A0%95%EC%9A%B0
https://www.youtube.com/@hyb11
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EC%9C%A0%EC%86%8C%EB%85%84%EB%86%8D%EA%B5%AC%EC%97%B0%EB%A7%B9
https://www.youtube.com/@eun9696
https://www.youtube.com/@%EB%8F%99%EB%B6%80%EA%B5%90%EC%9C%A1%EC%B2%AD%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 농구연구소 B-LAB | 635 | 947 |
| [BDR]동아리농구방 | 327 | 630 |
| KBA Live | 174 | 241 |
| 아이레코드 | 61 | 61 |
| 이준희 | 59 | 128 |
| 득점왕TV  김포SK 검단 엘리트 농구교실 | 59 | 88 |
| iTOP21sports | 56 | 99 |
| 울산농구인의 방 | 51 | 144 |
| HoopBeats | 46 | 52 |
| 팀파이브바스켓볼TV | 42 | 46 |
| 농구찐 | 37 | 37 |
| Team KCK | 33 | 38 |
| 구리리얼농구교실 | 33 | 33 |
| 정관장 x 양주 키움 농구교실 | 32 | 43 |
| 루틴 | 32 | 36 |
| tony Lee | 31 | 38 |
| 찬호의농구 | 30 | 34 |
| 농구선수 이하랑 | 30 | 30 |
| 송파창스 | 29 | 33 |
| KBA Live2 | 27 | 27 |
| 의정부시농구협회 | 26 | 41 |
| S&K U-12 | 25 | 25 |
| 김포sk DY엘리트농구 | 23 | 25 |
| 서울특별시 농구협회 | 21 | 27 |
| 우아래형제 | 20 | 20 |
| Team6 Basketball 팀식스 중3 | 19 | 23 |
| 전주스포츠클럽농구팀 | 19 | 20 |
| 농구랑놀자 | 17 | 32 |
| JIHOO.NO5 | 16 | 18 |
| 겜돌리 | 16 | 16 |
| 전주JJ SPORTS | 16 | 16 |
| 더그릿 라이브방송(u12,고등부) | 16 | 16 |
| No.9 방인영 | 16 | 16 |
| KBL TV | 15 | 17 |
| jjong | 14 | 16 |
| 인남해스포츠 | 13 | 13 |
| 트웰브미디어 | 12 | 17 |
| 후아유 | 12 | 12 |
| Team6 Basketball 팀식스 농구 중1 | 11 | 11 |
| 울산엠아이디농구단 | 10 | 29 |
| 아산 우리 U12대표팀 | 10 | 10 |
| PianoGroovesBass | 10 | 10 |
| 우아한스포츠 | 10 | 10 |
| 농구기록장 | 10 | 10 |
| 한국초등농구연맹 | 9 | 56 |
| 김은석 | 9 | 9 |
| 소도서관 | 8 | 8 |
| TRΞECODE | 8 | 8 |
| 사랑스포츠 | 7 | 7 |
| riccone choi | 7 | 7 |
| Son of basketball | 6 | 9 |
| 승우승현 | 6 | 7 |
| eunsoulmate🎨🏀 | 6 | 7 |
| 우유아빠 농구 | 6 | 6 |
| 전주호성중학교 농구 및 축구부 | 6 | 6 |
| 유준용 | 6 | 6 |
| JWAN HOOPS | 6 | 6 |
| SPORTS BQ | 6 | 6 |
| 정영화 | 5 | 6 |
| 백곰 is | 5 | 5 |
| 김태용 | 5 | 5 |
| BEAT MONSTER | 5 | 5 |
| 안산TOP basketball | 5 | 5 |
| 김용수 | 5 | 5 |
| 클러치타임스포츠 | 5 | 5 |
| Jh Lim | 5 | 5 |
| No.5 오주원 | 5 | 5 |
| 김포소노농구티비 | 5 | 5 |
| 김도윤 농구영상🏀 | 4 | 11 |
| 축구신동하TV x RUHA Basketball | 4 | 6 |
| 전설의마선생 | 4 | 5 |
| Yenooh | 4 | 5 |
| Again | 4 | 5 |
| SUOH_55 | 4 | 4 |
| kwonda | 4 | 4 |
| 전진환 | 4 | 4 |
| 천호진 | 4 | 4 |
| 래용 | 4 | 4 |
| 한기범농구교실(Hankibum's Basketball) | 4 | 4 |
| basket_clutchs | 4 | 4 |
| Daegu Basketball Association | 3 | 15 |
| NSB 농심카페 3X3 농구 대회 | 3 | 9 |
| Kuanmagic TV | 3 | 9 |
| SuperTeammo | 3 | 6 |
| 후현하_농라벨🏀 | 3 | 6 |
| 배홍규 | 3 | 4 |
| Gimpo Hoopstar | 3 | 3 |
| 리얼농구교실 | 3 | 3 |
| spkt | 3 | 3 |
| DIT농구 | 3 | 3 |
| 고구마tv | 3 | 3 |
| 라이브온 미디어 | 3 | 3 |
| 장채원 | 3 | 3 |
| 고창고등학교 | 3 | 3 |
| JBS 장검중학교 방송부 | 3 | 3 |
| 김정호 | 3 | 3 |
| Mr. Kyle So | 3 | 3 |
| YOON | 2 | 4 |
| 어쩌다농구맘 | 2 | 4 |
| 가래떡누나 | 2 | 4 |
| 환상의 케미 | 2 | 3 |
| 쓰리에스 | 2 | 3 |
| 축복의지팡이 | 2 | 2 |
| JNG 경기 영상 | 2 | 2 |
| 현이 정이의 농구 저장소 | 2 | 2 |
| chan | 2 | 2 |
| MJ HOOPER | 2 | 2 |
| 삼성썬더스 파주운정점 | 2 | 2 |
| 한준 | 2 | 2 |
| 이대훈 | 2 | 2 |
| 바스켓비터즈_Of_더그릿 | 2 | 2 |
| 전라중농구부 | 2 | 2 |
| 포비스 스포츠 클럽 | 2 | 2 |
| kwanghee lee | 2 | 2 |
| S&K U-14 | 2 | 2 |
| kai basketball | 2 | 2 |
| W클럽티비 | 2 | 2 |
| LALALULU1214 | 2 | 2 |
| BINGOMAN | 2 | 2 |
| cotion61 | 2 | 2 |
| Underdog Club Basketball(Dad and Son) | 2 | 2 |
| J&J | 1 | 2 |
| bluesky의 채널 (bluesky) | 1 | 2 |
| 리틀커리 하랑 [ Little Curry HARANG ] | 1 | 2 |
| 바스켓퀵티비 | 1 | 2 |
| 송승윤 | 1 | 1 |
| 홍spirit | 1 | 1 |
| 하이피스포츠 | 1 | 1 |
| EHYUNG PARK | 1 | 1 |
| 문경곤 | 1 | 1 |
| joshua | 1 | 1 |
| KCC 이지스 유소년 대표팀 스킬팩토리 주니어 | 1 | 1 |
| 더그릿 Born in 2013 | 1 | 1 |
| 소소자매 아빠 | 1 | 1 |
| 김소희 | 1 | 1 |
| 농친놈 에미^^;; | 1 | 1 |
| seung hoon lee | 1 | 1 |
| Ryan kang | 1 | 1 |
| mom kim | 1 | 1 |
| 슛돌이MJ | 1 | 1 |
| 아삼썬 2015년생 (🏀No.12 챔's) | 1 | 1 |
| 호현시가(家) | 1 | 1 |
| 농구바라기 | 1 | 1 |
| S.J Hwang | 1 | 1 |
| 하준우 농구일기 | 1 | 1 |
| 스브스스포츠 SUBUSU SPORTS | 1 | 1 |
| 무주중농구부 | 1 | 1 |
| Ha | 1 | 1 |
| 농농농구 | 1 | 1 |
| 탁구는 영화다 Lite | 1 | 1 |
| 지환바스켓 JihwanBasket | 1 | 1 |
| 동동팜 | 1 | 1 |
| BALLNERD | 1 | 1 |
| BOGYEOM_DREAM | 1 | 1 |
| 비비농구클럽 | 1 | 1 |
| foriand Joo | 1 | 1 |
| 아산삼성16년생 | 1 | 1 |
| ForYouTube[포유튜브] | 1 | 1 |
| 민재농구스토리 | 1 | 1 |
| STUDIO_ROKEUN | 1 | 1 |
| 농번기 | 1 | 1 |
| [Swish Brothers] | 1 | 1 |
| 제농회 JBLC No.77 | 1 | 1 |
| 박찬영 | 1 | 1 |
| 열정은패션 | 1 | 1 |
| 쪼르꼬 Cat Zzorkko | 1 | 1 |
| 유스픽 | 1 | 1 |
| GN CHOI | 1 | 1 |
| 성남고등학교 방송부 COSMOS | 1 | 1 |
| KDY | 1 | 1 |
| 올댓바스켓_AllThatBasket | 1 | 1 |
| 스포츠클래식 SportsClassic | 1 | 1 |
| SK knights | 1 | 1 |
| 덩크부부tv | 1 | 1 |
| 업스포츠 구성점 | 1 | 1 |
| 은농 | 1 | 1 |
| 미르네 농구 기록. | 1 | 1 |
| 한국농구발전연구소 | 1 | 1 |
| 지땡지땡 | 1 | 1 |
| 제천시야구협회(송학구장) | 1 | 1 |
| 양구 스포츠 | 1 | 1 |
| 차현덕 | 1 | 1 |
| 팀시리우스 | 1 | 1 |
| 대동초 축구부 29기  (2013년생) | 1 | 1 |
| 축구짜니 | 1 | 1 |
| JK PARK | 1 | 1 |
| TEAM6 FC [팀식스 유소년축구클럽] | 1 | 1 |
| 팀시리우스 | 1 | 1 |
| 하얀그림자. | 1 | 1 |
| 사커클럽의왕정우 | 1 | 1 |
| 용인 FCU15 홍영빈 축구이야기 | 1 | 1 |
| 한국유소년농구연맹 | 1 | 1 |
| [EHF]  Eun&Han's Family | 1 | 1 |
| 인천광역시  동부교육장배 학교스포츠클럽 | 1 | 1 |

</details>

### 엘리트 통합 (초·중·고·대) — 96개 채널

```text
https://www.youtube.com/@KSSBF_TV
https://www.youtube.com/@KUSFSPORT_TV
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EC%B4%88%EB%93%B1%EB%86%8D%EA%B5%AC%EC%97%B0%EB%A7%B9
https://www.youtube.com/@basket-lab
https://www.youtube.com/@GGD_BASKET
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@%EB%B0%B1%EB%A7%88%EB%A6%AC%EA%B7%B8%EB%86%8D%EA%B5%AC%EC%82%AC%EB%AC%B4%EA%B5%AD
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EB%9E%91%EB%86%80%EC%9E%90
https://www.youtube.com/@kubf1964
https://www.youtube.com/@hsddunkyoutube9708
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%86%8D%EA%B5%AC%EB%8F%99%ED%98%B8%EC%9D%B8%EB%93%A4%EC%9D%98%EB%B0%A9
https://www.youtube.com/@TV-lm7oq
https://www.youtube.com/@ABC-ee7py
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@choikunman
https://www.youtube.com/@JUNWOOLEE515
https://www.youtube.com/@%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91-y5b
https://www.youtube.com/@sonofbasketball
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EC%9D%B8%EC%83%9D%EA%B2%8C%EC%9E%84%EC%A0%80%EC%9E%A5%EC%86%8C
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EC%98%81%EC%83%81%EC%A7%91
https://www.youtube.com/@bball_in_love
https://www.youtube.com/@ilixzxili
https://www.youtube.com/@iho_finals_basketball_team
https://www.youtube.com/@%ED%95%98%EB%A9%B4%ED%95%98%EC%A3%A0
https://www.youtube.com/@p.e.time-7731
https://www.youtube.com/@uoubasketkirin
https://www.youtube.com/@Thek_basketball
https://www.youtube.com/@mbcsports01
https://www.youtube.com/@fivetrue3129
https://www.youtube.com/@cspeptv
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%8C%80%EB%86%8D%EA%B5%AC%EB%B6%80
https://www.youtube.com/@%EA%B9%80%EB%8C%80%ED%99%98-n1z
https://www.youtube.com/@%EB%A7%A8%ED%88%AC%EB%A7%A8%ED%9B%84%EB%8B%88-v1v
https://www.youtube.com/@%EA%B3%BD%EC%8C%A4%EC%8A%A4%ED%81%B4
https://www.youtube.com/@WKBL_official
https://www.youtube.com/@%EC%9A%A9MingySPORTS
https://www.youtube.com/@%ED%95%98%EC%A0%95%ED%98%81%EC%95%84%EB%8B%88%EB%8B%A4
https://www.youtube.com/@IRONMAN.LEEteacher
https://www.youtube.com/@%EC%8B%9C%ED%9D%A5TOP2024-m3m
https://www.youtube.com/@%EC%86%A1%EC%9C%A0%EA%B7%BC-v3j
https://www.youtube.com/@%EB%A3%A8%EB%82%8C%EC%9E%88%EB%8B%A4
https://www.youtube.com/@knhba
https://www.youtube.com/@soul-nw3zc
https://www.youtube.com/@ice_climberlee
https://www.youtube.com/@%EB%B2%8C%ED%82%A4%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@%EB%AC%B8%EC%A2%85%EC%9A%B0-r8p
https://www.youtube.com/@%EB%A6%AC%EB%B0%94%EC%99%95%EA%B9%80%EB%A6%AC%EB%B0%94
https://www.youtube.com/@%EC%9D%B4%EC%A0%95%EC%B2%A0-h8r
https://www.youtube.com/@tombseo
https://www.youtube.com/@slowbystiz7215
https://www.youtube.com/@%EC%99%80%EC%9D%B4%EB%94%94-h2i
https://www.youtube.com/@y_xvro
https://www.youtube.com/@TV-ru2go
https://www.youtube.com/@tv-bi2yc
https://www.youtube.com/@dstv9299
https://www.youtube.com/@kokoma_ho
https://www.youtube.com/@eju-r3p
https://www.youtube.com/@%EC%B5%9C%EC%8A%B9%ED%98%84-c7e
https://www.youtube.com/@%EC%9D%BC%ED%83%9D%EC%96%B4%ED%83%9D
https://www.youtube.com/@%ED%98%84-e6x2b
https://www.youtube.com/@aewolidul
https://www.youtube.com/@SPIKEWAR_official
https://www.youtube.com/@mopic_films
https://www.youtube.com/@%EC%8B%A0%EC%97%84%EC%A4%91%ED%95%99%EA%B5%90%EB%B0%A9%EC%86%A1%EB%B6%80
https://www.youtube.com/@%EA%B1%B4%EB%86%8D%EC%A6%90%EB%86%8D%ED%95%B4%EC%9A%94
https://www.youtube.com/@N_music250
https://www.youtube.com/@dkfxhdaos
https://www.youtube.com/@coachsabu
https://www.youtube.com/@%EB%8F%99%ED%96%89%EC%8A%A4%ED%8F%AC%EC%B8%A0TV
https://www.youtube.com/@%EC%83%81%EB%AA%85%EC%A4%91%EC%97%AD%EC%82%AC%EC%83%98
https://www.youtube.com/@%EC%B6%98%EC%B2%9C%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD-s7w
https://www.youtube.com/@omni_QUEEN18
https://www.youtube.com/@chachaming_
https://www.youtube.com/@deutschmotors
https://www.youtube.com/@%EB%B3%91%EC%A4%80%EC%A1%B0-j1y
https://www.youtube.com/@ILLIT_official
https://www.youtube.com/@beolmal
https://www.youtube.com/@%EC%9C%A0%ED%83%9C%EB%B3%B5TV
https://www.youtube.com/@KOVOvolley
https://www.youtube.com/@bnktv9784
https://www.youtube.com/@playingball-sh
https://www.youtube.com/@%EC%9C%A4%EC%84%9C%EC%A7%84-x2m
https://www.youtube.com/@Angsoomonyoutube
https://www.youtube.com/@KwonHJ.Basketball
https://www.youtube.com/@in-hu4rd
https://www.youtube.com/@%EB%8C%80%ED%95%9C%ED%95%98%ED%82%A4%ED%98%91%ED%9A%8C
https://www.youtube.com/@yoon-dj
https://www.youtube.com/@%ED%99%8D%EC%A7%80%EC%9A%B0-z7m
https://www.youtube.com/@Kimgisa.
https://www.youtube.com/@user-MagicNo.3
https://www.youtube.com/@SIBABASKETBALL
https://www.youtube.com/@HatsumK
https://www.youtube.com/@bipbip_go
https://www.youtube.com/@mphong65
https://www.youtube.com/@%EC%9D%B4%EC%9D%91%ED%9A%A8
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 한국중고농구연맹 \| KSSBF | 166 | 167 |
| KUSF SPORT | 101 | 102 |
| 한국초등농구연맹 | 45 | 56 |
| 농구연구소 B-LAB | 41 | 947 |
| 경기도농구협회 | 36 | 39 |
| KBA Live | 21 | 241 |
| 충남대학교 백마리그 농구 사무국 | 18 | 18 |
| 이준희 | 15 | 128 |
| 농구랑놀자 | 15 | 32 |
| 한국대학농구연맹 | 12 | 12 |
| HSD DUNK Youtube | 11 | 13 |
| 울산농구인의 방 | 9 | 144 |
| 🏀아아농TV🏀 | 5 | 20 |
| 공주대학교 ABC | 5 | 5 |
| iTOP21sports | 4 | 99 |
| 농농TV | 4 | 5 |
| tony Lee | 3 | 38 |
| 서울특별시 농구협회 | 3 | 27 |
| Son of basketball | 3 | 9 |
| 농구인생 게임저장소 | 3 | 7 |
| 농구영상집 | 3 | 5 |
| 뽈인러브 | 3 | 5 |
| 최승브로 | 3 | 4 |
| 이호중 파이널스 여자 농구부 | 3 | 3 |
| 하면하죠 | 3 | 3 |
| P.E. TIME! 체육시간 | 3 | 3 |
| 울산대 기린배 농구대회 | 3 | 3 |
| The K농구리그 | 3 | 3 |
| 스탐 | 3 | 3 |
| fivetrue | 2 | 4 |
| 학교체육진흥회 | 2 | 3 |
| 울산대 농구부 | 2 | 2 |
| 김대환 | 2 | 2 |
| 맨투맨후니 | 2 | 2 |
| 곽쌤스클 | 2 | 2 |
| 여농티비 | 2 | 2 |
| 용(Mingy) SPORTS | 2 | 2 |
| 세명고농구부 | 1 | 3 |
| 이선생 | 1 | 2 |
| 시흥TOP2024 | 1 | 2 |
| 송유근 | 1 | 2 |
| 루낌있다. | 1 | 1 |
| KNHBA | 1 | 1 |
| 한남대 농구부soul | 1 | 1 |
| 등반여신 | 1 | 1 |
| 벌키농구교실 | 1 | 1 |
| 문종우 | 1 | 1 |
| 리바왕김리바 | 1 | 1 |
| 이정철 | 1 | 1 |
| 서지승의 농구 다이어리 | 1 | 1 |
| 전형준 | 1 | 1 |
| 와이디 | 1 | 1 |
| 이연우 | 1 | 1 |
| 쏭킬런TV | 1 | 1 |
| 농구영상tv | 1 | 1 |
| DsTV “시퓨” | 1 | 1 |
| 한승호 | 1 | 1 |
| eju | 1 | 1 |
| 초이T | 1 | 1 |
| 일택어택 | 1 | 1 |
| 김동현 | 1 | 1 |
| 애월아이둘 | 1 | 1 |
| 스파이크워 | 1 | 1 |
| MOST pictures | 1 | 1 |
| 신엄중학교 방송부 | 1 | 1 |
| 수삼촌 | 1 | 1 |
| Norbert Sport Talk | 1 | 1 |
| 유타콩 | 1 | 1 |
| 이형주교수의 농구학 | 1 | 1 |
| 동행 스포츠TV | 1 | 1 |
| 상명중역사샘 | 1 | 1 |
| 춘천스포츠클럽 | 1 | 1 |
| 옴니QUEEN | 1 | 1 |
| 경기외고 방송부 CHIME | 1 | 1 |
| BMW 공식 딜러 도이치 모터스 | 1 | 1 |
| 병준조 | 1 | 1 |
| ILLIT | 1 | 1 |
| 벌말초 농구부 | 1 | 1 |
| 유태복TV | 1 | 1 |
| KOVO | 1 | 1 |
| 썸 TV [부산은행 BNK 썸 여자프로농구단] | 1 | 1 |
| 김승현의 공놀이 | 1 | 1 |
| 윤서진 | 1 | 1 |
| 앵수몬 유튜브🏐 | 1 | 1 |
| 권혁준 바스켓볼 | 1 | 1 |
| 2in1 | 1 | 1 |
| 대한하키협회 | 1 | 1 |
| 윤동준 농구 | 1 | 1 |
| 홍지우 | 1 | 1 |
| 농구 민자매 | 1 | 1 |
| JJ_’s basketball | 1 | 1 |
| SIBA BASKETBALL | 1 | 1 |
| DavidKang56 | 1 | 1 |
| 빕빕고 | 1 | 1 |
| myeongpyo hong | 1 | 1 |
| 이응효 | 1 | 1 |

</details>

### 핵심 채널 (전 종별, 수집 영상 10개 이상) — 66개 채널

```text
https://www.youtube.com/@basket-lab
https://www.youtube.com/@BDRBASKET
https://www.youtube.com/@kbalive1925
https://www.youtube.com/@KSSBF_TV
https://www.youtube.com/@%EC%9A%B8%EC%82%B0%EB%86%8D%EA%B5%AC%EB%8F%99%ED%98%B8%EC%9D%B8%EB%93%A4%EC%9D%98%EB%B0%A9
https://www.youtube.com/@middleschoolbasketball
https://www.youtube.com/@KUSFSPORT_TV
https://www.youtube.com/@iTOP21sports
https://www.youtube.com/@TV-qy9mv
https://www.youtube.com/@%EC%95%84%EC%9D%B4%EB%A0%88%EC%BD%94%EB%93%9C
https://www.youtube.com/@%ED%95%9C%EA%B5%AD%EC%B4%88%EB%93%B1%EB%86%8D%EA%B5%AC%EC%97%B0%EB%A7%B9
https://www.youtube.com/@HoopBeatsTV
https://www.youtube.com/@TV-mq1se
https://www.youtube.com/@%EC%96%91%EC%A3%BC%ED%82%A4%EC%9B%80%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@%EC%9D%98%EC%A0%95%EB%B6%80%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@GGD_BASKET
https://www.youtube.com/@Team_kck
https://www.youtube.com/@JUNWOOLEE515
https://www.youtube.com/@%ED%96%89%EB%B3%B5%EB%B0%94%EC%9D%B4%EB%9F%AC%EC%8A%A4-n2y
https://www.youtube.com/@Routine91
https://www.youtube.com/@%EC%B0%AC%ED%98%B8%EC%9D%98%EB%86%8D%EA%B5%AC
https://www.youtube.com/@%EA%B5%AC%EB%A6%AC%EB%A6%AC%EC%96%BC%EB%86%8D%EA%B5%AC%EA%B5%90%EC%8B%A4
https://www.youtube.com/@songpachangs
https://www.youtube.com/@%EB%86%8D%EA%B5%AC%EB%9E%91%EB%86%80%EC%9E%90
https://www.youtube.com/@hr_215
https://www.youtube.com/@ulsanmid
https://www.youtube.com/@%EC%84%9C%EC%9A%B8%ED%8A%B9%EB%B3%84%EC%8B%9C%EB%86%8D%EA%B5%AC%ED%98%91-y5b
https://www.youtube.com/@i-league6904
https://www.youtube.com/@%ED%95%8D%EC%AA%BC
https://www.youtube.com/@gmcty321
https://www.youtube.com/@kwbl9959
https://www.youtube.com/@team6basketball595
https://www.youtube.com/@%EC%A0%84%EC%A3%BC%EC%8A%A4%ED%8F%AC%EC%B8%A0%ED%81%B4%EB%9F%BD%EB%86%8D%EA%B5%AC%ED%8C%80
https://www.youtube.com/@%EC%9A%B0%EC%95%84%EB%9E%98%ED%98%95%EC%A0%9C
https://www.youtube.com/@TV-lm7oq
https://www.youtube.com/@snp4037
https://www.youtube.com/@JIHOO.NO5
https://www.youtube.com/@%EB%B0%B1%EB%A7%88%EB%A6%AC%EA%B7%B8%EB%86%8D%EA%B5%AC%EC%82%AC%EB%AC%B4%EA%B5%AD
https://www.youtube.com/@tvpmgsports
https://www.youtube.com/@onkbl
https://www.youtube.com/@twelvemedia
https://www.youtube.com/@%EC%95%88%EC%96%91%EA%B3%BC%EC%B2%9C%EA%B5%90%EC%9C%A1%EC%A7%80%EC%9B%90%EC%B2%AD
https://www.youtube.com/@saylove1130
https://www.youtube.com/@%EA%B2%9C%EB%8F%8C%EB%A6%AC-e4q
https://www.youtube.com/@%EC%A0%84%EC%A3%BCJJ
https://www.youtube.com/@%EA%B9%80%EB%B3%91%ED%95%84-n1s
https://www.youtube.com/@B.I.Y9
https://www.youtube.com/@DaeguBasketballAssociation
https://www.youtube.com/@hsddunkyoutube9708
https://www.youtube.com/@%ED%95%B4%EC%B0%AC%EB%86%8D%EA%B5%AC
https://www.youtube.com/@%EC%9D%B8%EB%82%A8%ED%95%B4%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@%ED%9B%84%EC%95%84%EC%9C%A02865
https://www.youtube.com/@ssipsagi_duo
https://www.youtube.com/@%EC%A4%91%EA%B5%AC%EB%86%8D%EA%B5%AC%ED%98%91%ED%9A%8C
https://www.youtube.com/@kubf1964
https://www.youtube.com/@%EA%B9%80%ED%83%9C%ED%98%95-l4g4l
https://www.youtube.com/@%EC%95%84%EA%B8%B0%EC%99%80%EB%82%98-no.1
https://www.youtube.com/@asportsstory
https://www.youtube.com/@team6basketball3
https://www.youtube.com/@%EA%B9%80%EB%8F%84%EC%9C%A4-t7x-w3t
https://www.youtube.com/@kwbf-official
https://www.youtube.com/@%EC%A7%80%ED%98%95%EB%86%8D%EA%B5%AC%EA%B8%B0%EB%A1%9D
https://www.youtube.com/@%EC%86%90%EB%AF%BC%EC%9A%B0-m8o
https://www.youtube.com/@%EC%9A%B0%EC%95%84%ED%95%9C%EC%8A%A4%ED%8F%AC%EC%B8%A0
https://www.youtube.com/@%EB%93%9C%EB%93%9C%EB%93%9C-y8k
https://www.youtube.com/@s_yoonje
```

<details><summary>채널명·영상 수 보기</summary>

| 채널명 | 해당 종별 영상 | 전체 수집 영상 |
|---|---:|---:|
| 농구연구소 B-LAB | 947 | 947 |
| [BDR]동아리농구방 | 630 | 630 |
| KBA Live | 241 | 241 |
| 한국중고농구연맹 \| KSSBF | 167 | 167 |
| 울산농구인의 방 | 144 | 144 |
| 이준희 | 128 | 128 |
| KUSF SPORT | 102 | 102 |
| iTOP21sports | 99 | 99 |
| 득점왕TV  김포SK 검단 엘리트 농구교실 | 88 | 88 |
| 아이레코드 | 61 | 61 |
| 한국초등농구연맹 | 56 | 56 |
| HoopBeats | 52 | 52 |
| 팀파이브바스켓볼TV | 46 | 46 |
| 정관장 x 양주 키움 농구교실 | 43 | 43 |
| 의정부시농구협회 | 41 | 41 |
| 경기도농구협회 | 39 | 39 |
| Team KCK | 38 | 38 |
| tony Lee | 38 | 38 |
| 농구찐 | 37 | 37 |
| 루틴 | 36 | 36 |
| 찬호의농구 | 34 | 34 |
| 구리리얼농구교실 | 33 | 33 |
| 송파창스 | 33 | 33 |
| 농구랑놀자 | 32 | 32 |
| 농구선수 이하랑 | 30 | 30 |
| 울산엠아이디농구단 | 29 | 29 |
| 서울특별시 농구협회 | 27 | 27 |
| KBA Live2 | 27 | 27 |
| S&K U-12 | 25 | 25 |
| 김포sk DY엘리트농구 | 25 | 25 |
| 한국휠체어농구연맹 TV | 24 | 24 |
| Team6 Basketball 팀식스 중3 | 23 | 23 |
| 전주스포츠클럽농구팀 | 20 | 20 |
| 우아래형제 | 20 | 20 |
| 🏀아아농TV🏀 | 20 | 20 |
| SNP 네트워크 | 20 | 20 |
| JIHOO.NO5 | 18 | 18 |
| 충남대학교 백마리그 농구 사무국 | 18 | 18 |
| PMGSPORTS | 18 | 18 |
| KBL TV | 17 | 17 |
| 트웰브미디어 | 17 | 17 |
| 안양과천교육지원청 | 17 | 17 |
| jjong | 16 | 16 |
| 겜돌리 | 16 | 16 |
| 전주JJ SPORTS | 16 | 16 |
| 더그릿 라이브방송(u12,고등부) | 16 | 16 |
| No.9 방인영 | 16 | 16 |
| Daegu Basketball Association | 15 | 15 |
| HSD DUNK Youtube | 13 | 13 |
| 해찬농구 | 13 | 13 |
| 인남해스포츠 | 13 | 13 |
| 후아유 | 12 | 12 |
| OGEUM | 12 | 12 |
| 중구농구협회 | 12 | 12 |
| 한국대학농구연맹 | 12 | 12 |
| 김태형 | 11 | 11 |
| 아기와나 | 11 | 11 |
| A Sports Story | 11 | 11 |
| Team6 Basketball 팀식스 농구 중1 | 11 | 11 |
| 김도윤 농구영상🏀 | 11 | 11 |
| 대한장애인농구협회 | 10 | 10 |
| 아산 우리 U12대표팀 | 10 | 10 |
| PianoGroovesBass | 10 | 10 |
| 우아한스포츠 | 10 | 10 |
| 드드드 | 10 | 10 |
| 농구기록장 | 10 | 10 |

</details>

## 4. 참고·주의

- **범용 방송 채널 (7개, 게재위치 제외 권장)**: 펜앤마이크TV(14), 울산종합일보UJ&TV(8), MBC Sports+(7), KBS N SPORTS(2), KBS Entertain(1), 제천뉴스윈  (1), 한국해양대학교 방송국 MOBS(1)
- **URL 미확보 채널 (9개)**: 아산 삼성썬더스 U12 대표팀(6), 박하람🏀(4), 시흥 리틀 썬더스 U12(4), 올스(3), 인성여자고등학교홍보채널(1), KYBL(1), 양승화(1), 봉의고등학교 학생회(1), 옥천향수리그(1) — 대표 영상이 비공개·삭제돼 주소를 받지 못했다.
- 영상 1~2개뿐인 채널이 287개다(개인 학부모·선수 채널). 게재위치 수가 많으면 노출이 분산되므로 초기에는 3장의 `핵심 채널` 묶음으로 시작하고, 종별 캠페인에서 해당 종별 목록을 추가하는 구성을 권장한다.
- 개인·학부모 채널은 구독자가 적어 광고 인벤토리(수익 창출 미설정 채널 포함)가 거의 없을 수 있다. 게재위치 보고서에서 노출 0인 채널은 정리한다.
- 유소년 채널 중 '아동용'으로 설정된 영상에는 개인 맞춤 광고·맞춤 세그먼트가 적용되지 않는다. 게재위치(문맥) 타겟팅은 가능하다.
- 기존 루트의 `YOUTUBE_TARGET_CHANNELS.md`(354개 채널)는 이전 시점 집계다. 이 문서는 2026-12-23 DB 기준으로 다시 집계한 것으로, 수치가 다르면 이 문서가 최신이다.
- 채널 ID 주소(`/channel/UC…`)가 필요한 경우 Cloud SQL `youtube_channels` 테이블(193개)에 `channel_id`가 있다. 이 문서 채널 중 193개가 이름으로 매칭된다.

<details><summary>채널 ID 주소 매칭 목록</summary>

| 채널명 | 채널 ID 주소 |
|---|---|
| 농구연구소 B-LAB | https://www.youtube.com/channel/UC_nzf2esfytFlA0Z2ht4LLA |
| [BDR]동아리농구방 | https://www.youtube.com/channel/UC9zATDZA99gA76-fH6Q12VQ |
| KBA Live | https://www.youtube.com/channel/UCI35ofL624ZtBAOYxZayUww |
| 울산농구인의 방 | https://www.youtube.com/channel/UC2JYzAFKCnel3q3H0pldORg |
| 이준희 | https://www.youtube.com/channel/UCClHNYozesAYUXSLZupBPtw |
| KUSF SPORT | https://www.youtube.com/channel/UCLp6fbMCDB9nGl53FGbzUBA |
| iTOP21sports | https://www.youtube.com/channel/UCyNvqw6Xo4cAJmuWP84CIow |
| 득점왕TV  김포SK 검단 엘리트 농구교실 | https://www.youtube.com/channel/UCrHxsbeKV5eJOX4pavGLp8Q |
| 아이레코드 | https://www.youtube.com/channel/UCRAQ8JFmeKNjuTjSBHbWgIg |
| 한국초등농구연맹 | https://www.youtube.com/channel/UCJDh8_y_4xCoUBR9NHYwZ_A |
| HoopBeats | https://www.youtube.com/channel/UCZDmWypPmwkd2_lQRh9-mTQ |
| 팀파이브바스켓볼TV | https://www.youtube.com/channel/UCIh2wqt-DJOnhUxUxVK7ihQ |
| 정관장 x 양주 키움 농구교실 | https://www.youtube.com/channel/UCLsZJo6Bh-a56IXuAA-bQ_Q |
| 의정부시농구협회 | https://www.youtube.com/channel/UCLrGmIOQ5ioxi-hAQTA11uA |
| 경기도농구협회 | https://www.youtube.com/channel/UCe1xy8eABBdy2lY1LOmhi8Q |
| Team KCK | https://www.youtube.com/channel/UCaZ1oolzT_sII8VO-CUzEKA |
| tony Lee | https://www.youtube.com/channel/UCuX5WR-5GdhZS_VLizOCacg |
| 농구찐 | https://www.youtube.com/channel/UC_YapoyFvrH2_W5VWTQyjdQ |
| 찬호의농구 | https://www.youtube.com/channel/UChRyqOC2ciGanrqZiWFqCPA |
| 구리리얼농구교실 | https://www.youtube.com/channel/UCHPr4-4l1Ufl_L5Zxr7IXMA |
| 송파창스 | https://www.youtube.com/channel/UC4tiDIyp33Ci7jDR3vRgyJg |
| 농구랑놀자 | https://www.youtube.com/channel/UCKBSFF-mJ9YD7IeBQzy2LQw |
| 농구선수 이하랑 | https://www.youtube.com/channel/UCaSJxslg9KaGVpP5b-BVGWA |
| 서울특별시 농구협회 | https://www.youtube.com/channel/UC0lJsw__XWv_Rmg9E-n7-0g |
| S&K U-12 | https://www.youtube.com/channel/UCDTRA0DTKEpQHvwfWAquLYA |
| 김포sk DY엘리트농구 | https://www.youtube.com/channel/UCq1lncSapgEd4D-IYN7fyxQ |
| 한국휠체어농구연맹 TV | https://www.youtube.com/channel/UCgKd0ExNxC6_X4Uc6tR0jAA |
| Team6 Basketball 팀식스 중3 | https://www.youtube.com/channel/UCB_d_-ClD3l3bx6Bptyah4g |
| 전주스포츠클럽농구팀 | https://www.youtube.com/channel/UCeLxR6zbZ_FZyViCI5nIZBw |
| 우아래형제 | https://www.youtube.com/channel/UCZ5fe0QQBUuh1v-L68HgZOg |
| 🏀아아농TV🏀 | https://www.youtube.com/channel/UCA7Dx-_qx4ydBKQcaeFnl7g |
| SNP 네트워크 | https://www.youtube.com/channel/UCri76yEFvuEYgk055Bz8Bcg |
| JIHOO.NO5 | https://www.youtube.com/channel/UCMC8Lln6-Sve6H3Yd-6iU_w |
| 충남대학교 백마리그 농구 사무국 | https://www.youtube.com/channel/UCCLbBSKsK95pX28cgmkz_LA |
| PMGSPORTS | https://www.youtube.com/channel/UCRjPT16GaUovZCVGFXd07wg |
| KBL TV | https://www.youtube.com/channel/UCoki0B1g_yItdxRWRxe_syg |
| 안양과천교육지원청 | https://www.youtube.com/channel/UCXyZWbVPyUZvvTQfrPRY6aQ |
| jjong | https://www.youtube.com/channel/UCCS0kXCVDnEP0bakv9iyZsA |
| 겜돌리 | https://www.youtube.com/channel/UCeOcE2bNooGvLY2kNGR4D9g |
| 전주JJ SPORTS | https://www.youtube.com/channel/UC2LbysnO66lJbeGInS4DYUg |
| 더그릿 라이브방송(u12,고등부) | https://www.youtube.com/channel/UCKqU7pf9cW6sSzNebinFB-g |
| No.9 방인영 | https://www.youtube.com/channel/UCeH-jB6Ujd8eoG--a7WstKQ |
| Daegu Basketball Association | https://www.youtube.com/channel/UCTOB5qA2DhXwJvhv9FozQfQ |
| 펜앤마이크TV | https://www.youtube.com/channel/UCOqCunaF9qVN8bXwsK0HT3g |
| 해찬농구 | https://www.youtube.com/channel/UCeoeGpelwcEhPtlAr4XZ3BA |
| 인남해스포츠 | https://www.youtube.com/channel/UCVD8-hoFZNQvnT2DzrL_znQ |
| 후아유 | https://www.youtube.com/channel/UC7oxIsoAvNuj8YpkANggnMg |
| OGEUM | https://www.youtube.com/channel/UCAU68Vn9KpNC_omIOSIS7-Q |
| 중구농구협회 | https://www.youtube.com/channel/UCVl_pLvAipcKXUCRdoc0bjg |
| 김태형 | https://www.youtube.com/channel/UCA38VlZYFw-ttW0ONdaAITg |
| 아기와나 | https://www.youtube.com/channel/UCTSNbho-Qm-x9O6tBl2pFeA |
| 김도윤 농구영상🏀 | https://www.youtube.com/channel/UC-Eiavd1ArIgut-6nAT1Dfg |
| 대한장애인농구협회 | https://www.youtube.com/channel/UCDLQh-UUjuRbooS85YBrtfg |
| 아산 우리 U12대표팀 | https://www.youtube.com/channel/UCoAQDfijkSbxUeta8DzQ57w |
| PianoGroovesBass | https://www.youtube.com/channel/UCEUWEF942qDZnLPCLKTunJQ |
| 우아한스포츠 | https://www.youtube.com/channel/UCz3ARLRRh4E0fURiooG5IEg |
| 농구기록장 | https://www.youtube.com/channel/UCAzyNbIpLvl3LRiBoQ5Ce6A |
| NSB 농심카페 3X3 농구 대회 | https://www.youtube.com/channel/UCkTff84At-0_0XFVRyp1Vpg |
| 김은석 | https://www.youtube.com/channel/UCYJaz0oBIyd2JMUfJjqNfUQ |
| Son of basketball | https://www.youtube.com/channel/UCFLzRAwGiq3wLaTCPyk3fpw |
| Kuanmagic TV | https://www.youtube.com/channel/UCB0JsQiOi5MRvG43vgiql9A |
| 상록장복 | https://www.youtube.com/channel/UCXgyZUv4XF2mQTIOUj6yNHw |
| 제주제일고등학교 청룡컵 | https://www.youtube.com/channel/UCGXBMfyyiKtDTcGF6DH5gAw |
| 소도서관 | https://www.youtube.com/channel/UCtUzahlRmpRmSSQF3FxJR1Q |
| TRΞECODE | https://www.youtube.com/channel/UCeih0pLl2A9EG4z6BjwoTfw |
| 히로 | https://www.youtube.com/channel/UCD_HATf0Qrq4ZuRYQVa7lFQ |
| MBC Sports+ | https://www.youtube.com/channel/UCMkrtzkegsLZJ1s6H7S0eKw |
| 사랑스포츠 | https://www.youtube.com/channel/UC3Medlja_Rx5MwzYkM2EoZQ |
| riccone choi | https://www.youtube.com/channel/UCX-F9QkfjoQnBZUfIV-JEYg |
| 승우승현 | https://www.youtube.com/channel/UCaA0zeF8VXZspZF53gEiRbA |
| 지완농구 | https://www.youtube.com/channel/UC9eMgewfd1FYv6D-_dVURGQ |
| eunsoulmate🎨🏀 | https://www.youtube.com/channel/UC2DkKCSCv_e9vB4-ilixJuw |
| SuperTeammo | https://www.youtube.com/channel/UCBnsLJyAwBpMhyJMilinJWg |
| 후현하_농라벨🏀 | https://www.youtube.com/channel/UCHfM8i0T8sNLtnuvZWyWXSQ |
| 대한지적장애인농구협회 | https://www.youtube.com/channel/UCE-jvnMPkHAL4ZO-Yapv9kQ |
| 전주시농구협회 | https://www.youtube.com/channel/UCemQdEaks3bywiRZNJKiq-A |
| 우유아빠 농구 | https://www.youtube.com/channel/UC5dFex1k8vQyrePPs-izRmw |
| 정영화 | https://www.youtube.com/channel/UCqKJrfZVDDczJmmD1DnL21w |
| 축구신동하TV x RUHA Basketball | https://www.youtube.com/channel/UCRmpuFeNHjgB3w_ABvZ0FdQ |
| 전주호성중학교 농구 및 축구부 | https://www.youtube.com/channel/UCIux_81Ay1etvbqUFL68-2Q |
| 염딱의 농구일기 | https://www.youtube.com/channel/UCTtY0rhg3VJ5DkSZTVlxbsA |
| 이시현 | https://www.youtube.com/channel/UCejnPl0wKwmXS7_VPMfSYDA |
| 전설의마선생 | https://www.youtube.com/channel/UCMtw_hjzpXcHBm-eK0WF07w |
| 백곰 is | https://www.youtube.com/channel/UCvHmMgiA_4Jszt2q_wrl3Pg |
| 김태용 | https://www.youtube.com/channel/UCFXuB95rQTe-8W7FKMhB18w |
| BEAT MONSTER | https://www.youtube.com/channel/UClIk38vvhFzmuip5DSE2Nsw |
| 안산TOP basketball | https://www.youtube.com/channel/UCelLxEfWIDvChTw04m-ClUQ |
| 농구영상집 | https://www.youtube.com/channel/UCPpYj0XThgVuVB0h5sfAF0g |
| Again | https://www.youtube.com/channel/UCJ2Zs36dWuzPUMbZ5GSg3ow |
| 달서구농구협회 | https://www.youtube.com/channel/UCt5zRw-MQJpviQMBfYqTyVA |
| 클러치타임스포츠 | https://www.youtube.com/channel/UClIaoSWSEjKN7M4DKJcaoQw |
| Jh Lim | https://www.youtube.com/channel/UC0IPwF4lMbRLSgXZUlxXQGA |
| 공주대학교 ABC | https://www.youtube.com/channel/UC648KMjlFjQfBS_F_2jh7CA |
| No.5 오주원 | https://www.youtube.com/channel/UC33XoVx3oQH0O--blpJZOGA |
| 김포소노농구티비 | https://www.youtube.com/channel/UCFO_KjWUFtaLsbdf6uMgdxQ |
| SUOH_55 | https://www.youtube.com/channel/UCo4OfIa3G1CuF-0SsgcwB1Q |
| 박하람🏀 | https://www.youtube.com/channel/UCsY0RSJZ2yXoA-NtwkpEzyg |
| 시립성북청소년센터 | https://www.youtube.com/channel/UCA9TlkK8aPgA92OJ-yB9d9A |
| 시흥 리틀 썬더스 U12 | https://www.youtube.com/channel/UC_INyAT8jukssSP-VSQX9bg |
| kwonda | https://www.youtube.com/channel/UCoWNXoWnT5lCOJqPLMGk5yw |
| 최승브로 | https://www.youtube.com/channel/UCYP0iYJqZsKqWFy0-Moe5Hw |
| YOON | https://www.youtube.com/channel/UCfP6k6oWicZsuJqs6bCXp6A |
| 어쩌다농구맘 | https://www.youtube.com/channel/UCnInvIt0ruQxAmovCZlU7fQ |
| 전진환 | https://www.youtube.com/channel/UCHmJiX4-EXJn4XaycmTmwTQ |
| 전남아이들 | https://www.youtube.com/channel/UCU_n7IXBdpQOyXrUHWZ8N3A |
| 박준명 | https://www.youtube.com/channel/UCKOgpa-IKQvlsqXMYvaSUMA |
| 천호진 | https://www.youtube.com/channel/UClYCrVCmJHUfM-ooIVuJPZQ |
| 슈팅핏, 스포츠의 즐거움 | https://www.youtube.com/channel/UC0fooR9-sctPCOn2F0VuwaA |
| Coach Yoon | https://www.youtube.com/channel/UCHySuRrTrV4oS28p8REzK0g |
| 래용 | https://www.youtube.com/channel/UChdZ7H0SnTkeUA7ibtU3M1g |
| 퍼스트농구교실 | https://www.youtube.com/channel/UC9t0p66vzP3pmsS8-uNwLgA |
| 한기범농구교실(Hankibum's Basketball) | https://www.youtube.com/channel/UCFuACqMTecEHFym062TzX8A |
| basket_clutchs | https://www.youtube.com/channel/UCShLtY2zsQyG-1npRFDMhJw |
| Gimpo Hoopstar | https://www.youtube.com/channel/UCNab9MssQTJx5u-nHlW5Iww |
| 리얼농구교실 | https://www.youtube.com/channel/UCsLDxNtRIzx-7rkeV73630w |
| spkt | https://www.youtube.com/channel/UCSb3Mx9SRKVIugxBivMWmoQ |
| lunexor | https://www.youtube.com/channel/UCAizSCqodRrLWmIyt9JeEUA |
| 고구마tv | https://www.youtube.com/channel/UC8snaXP2DlpUgiH7Q2t3v4g |
| 세명고농구부 | https://www.youtube.com/channel/UCq7B4IAHuq1gQzlT_CScn-A |
| 수민배 | https://www.youtube.com/channel/UCfwH6v_L2Ll4_Dvhg3XsbFA |
| 동현쌤 | https://www.youtube.com/channel/UCDl7UQ2lGGWC90IE4jq4hnw |
| 현대모비스 농구동호회 | https://www.youtube.com/channel/UCgUZ76RfcVQLZT-mrQx4nmQ |
| 고창고등학교 | https://www.youtube.com/channel/UCXeFyambZ731RduPp7HqCcA |
| JBS 장검중학교 방송부 | https://www.youtube.com/channel/UCo8XZ1Hq9nahJ72Qz9Y3ujQ |
| 환상의 케미 | https://www.youtube.com/channel/UCWehalwsOKsw1fcQnAJWJVQ |
| 쓰리에스 | https://www.youtube.com/channel/UCLhF48FqWw9KFi-X2h4M-1A |
| 김정호 | https://www.youtube.com/channel/UCJIfmAEjdIolCUYpS1XVg5w |
| 강직진 | https://www.youtube.com/channel/UCoNDHSkmYe0Gri3gbj5mr9w |
| 대전.세종 BB TEAM C'MON(커몬) | https://www.youtube.com/channel/UC6lUowokdb7Ttg5G03HhuKw |
| 축복의지팡이 | https://www.youtube.com/channel/UC9-E3Ihp1Bmsd5EN7BivgNg |
| 멀티플72 | https://www.youtube.com/channel/UC5lLzOGgcCdwOQaBv9R71Ww |
| JNG 경기 영상 | https://www.youtube.com/channel/UC58NflTDfvppBuYgggBMR4w |
| MJ HOOPER | https://www.youtube.com/channel/UCEw7N_foj1NWG-0ocy3zZPQ |
| bluesky의 채널 (bluesky) | https://www.youtube.com/channel/UC2p1UrAy7iW_k6xYyT_tWRg |
| 삼성썬더스 파주운정점 | https://www.youtube.com/channel/UCqLTglt4h1MoBE5RQiBDyLQ |
| 수원시농구협회 | https://www.youtube.com/channel/UCwMw9yPlD2LgW7AkFlvz9SQ |
| 이대훈 | https://www.youtube.com/channel/UCmEJnkMLgTGnc5yjeXA92VA |
| 관산똘똘이 | https://www.youtube.com/channel/UCW4xuW98WQzcA-9TAoP3fhw |
| 전라중농구부 | https://www.youtube.com/channel/UCuApOe5aF4CLpIvygEhGoGQ |
| 양전짱 | https://www.youtube.com/channel/UCLE-nE8rz8JJLf0XMgfOlBg |
| Kh | https://www.youtube.com/channel/UCZi-rcAHHIBcxCghIVjVfuw |
| kwanghee lee | https://www.youtube.com/channel/UCjf-WrQI4OD08CsvloFUbdw |
| RealBasketball | https://www.youtube.com/channel/UCbBIUaqUEfPocGxXIvnwpfQ |
| 리틀커리 하랑 [ Little Curry HARANG ] | https://www.youtube.com/channel/UC4_mAmA3RhDDMAA-GGpKgIg |
| LALALULU1214 | https://www.youtube.com/channel/UCCkWGA8KexyZsNj_MkSblew |
| 법조인 농구대회 | https://www.youtube.com/channel/UC3HbkH17hR-LqdbQpYYVR6A |
| 플렉스체대입시 일산교육원 | https://www.youtube.com/channel/UC9_rNuy4Cow67zea8kByb9w |
| cotion61 | https://www.youtube.com/channel/UCKB3P1QtBcYbJ2YCr1_TLeg |
| 맨투맨후니 | https://www.youtube.com/channel/UCeOC1GEKcT8EryG9MKcW_ng |
| 곽쌤스클 | https://www.youtube.com/channel/UCZdflCXx0ZrwIULbgoXFvRQ |
| Underdog Club Basketball(Dad and Son) | https://www.youtube.com/channel/UCDcgMH2vhwOT5wyJMOQV80Q |
| 한남대 농구부soul | https://www.youtube.com/channel/UC_8Xlddp2ZSEnH4-WajdEVA |
| 등반여신 | https://www.youtube.com/channel/UCOib5ho5gvOS3iPAHCyqbFQ |
| 서울삼육고등학교 SEOUL SAHMYOOK(구리) | https://www.youtube.com/channel/UC-fxfYEc4CGlNBJVFJNIplQ |
| seung hoon lee | https://www.youtube.com/channel/UC8Aa7uB2WTu3fCxz6Z5iKGw |
| 수삼촌 | https://www.youtube.com/channel/UCqTcmcVG5kNRm8UkIh7wVRg |
| 무주중농구부 | https://www.youtube.com/channel/UCPj8DWyuu9-hMTzWGnKU8AQ |
| 고령군농구협회 | https://www.youtube.com/channel/UC117NIuAV5e7MTrGJ359FNA |
| Norbert Sport Talk | https://www.youtube.com/channel/UC51wsmgTCOy3SPJ1TG60qZg |
| 유타콩 | https://www.youtube.com/channel/UCopGObPZJb75e4MPPd1OYWA |
| 비비농구클럽 | https://www.youtube.com/channel/UC5z2ttUEhFF8RzcKKOSzlsw |
| foriand Joo | https://www.youtube.com/channel/UCLE90jOmNHoChZVC0hmffyg |
| 아산삼성16년생 | https://www.youtube.com/channel/UCjU5zeKOO3TphLBAdwdel4Q |
| UUCM Beast | https://www.youtube.com/channel/UCv2-t5kWq2YYaTBQPmmrU1w |
| 수성구농구협회 | https://www.youtube.com/channel/UCFBU7UHjTrSZfVtyFTXZHOQ |
| ForYouTube[포유튜브] | https://www.youtube.com/channel/UC1SOA9Qp7iHSJnCZj0zyjwA |
| 체육 동우쌤 | https://www.youtube.com/channel/UC_Q10fYIDukVlNELUTmRiJw |
| 육복히 | https://www.youtube.com/channel/UC5mfxaKEYV1tMUiYAOQ5czg |
| Lee | https://www.youtube.com/channel/UCLtbifL5Cyush5fJTC9f39g |
| 서울대학교 방송 SUB | https://www.youtube.com/channel/UC9FhdNhixBiu4LUNyQY5fag |
| 이형주교수의 농구학 | https://www.youtube.com/channel/UCoO5rLybXPWdWnr0kfLuEPg |
| 민재농구스토리 | https://www.youtube.com/channel/UCeDzVaQBFweGGGjj6ZY4IuQ |
| STUDIO_ROKEUN | https://www.youtube.com/channel/UCSWhE31bDhSfh8GN6sDVTSQ |
| 농번기 | https://www.youtube.com/channel/UCtgsts2J4Q4nuypqtFMEeaA |
| 재희 정 | https://www.youtube.com/channel/UCFdQ_hpLVYi3TADtJsNF-cw |
| 요비코비농구 | https://www.youtube.com/channel/UC38ePN6kgvVvGm89wMb8bFA |
| Son's basketball | https://www.youtube.com/channel/UCkyexD5_bEKxlSwE6swFI9g |
| [Swish Brothers] | https://www.youtube.com/channel/UCBwHIVRY5KLfbWRiDlAJ3ow |
| 제농회 JBLC No.77 | https://www.youtube.com/channel/UCszWqyLjh-NUmSb8I_ERSbQ |
| 충남대학교 스포츠클럽 백마리그 농구 사무국 | https://www.youtube.com/channel/UCtUFIEJIQtm25FWkO_O5Trg |
| 피지컬e | https://www.youtube.com/channel/UCRrT3DuoIJroFMWXIn3RgWQ |
| 박찬영 | https://www.youtube.com/channel/UCFktOt_z6m0Z84pOnmkX1hg |
| 열정은패션 | https://www.youtube.com/channel/UCOxB4uLC9bZNqCGiHzxawoA |
| 쪼르꼬 Cat Zzorkko | https://www.youtube.com/channel/UCehI8pKZl1tTX33T9vIv3_w |
| 유스픽 | https://www.youtube.com/channel/UC1u53BewLZumbj5WB-gEF3Q |
| GN CHOI | https://www.youtube.com/channel/UCw3t639azt_sv6Pu6FsVLVg |
| 에어지니 | https://www.youtube.com/channel/UCKODUKAeIqeyyTijaGyS7Iw |
| KDY | https://www.youtube.com/channel/UCXrr4pF6o7sTSVdljK271jw |
| 올댓바스켓_AllThatBasket | https://www.youtube.com/channel/UCpcTqcwMwL8VbI7LPT3nGtQ |
| 스포츠클래식 SportsClassic | https://www.youtube.com/channel/UCt4bWJILlEo1hvsR224ASyA |
| SK knights | https://www.youtube.com/channel/UCbWb-pHh3ukDq6bIrGTIkxA |
| 덩크부부tv | https://www.youtube.com/channel/UCNUUAbEKAFzEP0TFfjPzyjw |
| 업스포츠 구성점 | https://www.youtube.com/channel/UC57C5s3ufe38uX7Ab5jy6WA |

</details>

