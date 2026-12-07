#!/usr/bin/env python3
"""API 키 없이 스키마·중복제거·필터링·번들 연동을 검증하는 테스트 스위트."""

from __future__ import annotations

import gzip
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

# research/ 디렉터리 또는 리포지토리 루트 어디서 실행해도 import 가능하도록 보장
RESEARCH_DIR = Path(__file__).resolve().parent
if str(RESEARCH_DIR) not in sys.path:
    sys.path.insert(0, str(RESEARCH_DIR))

import collect_and_summarize as cs  # noqa: E402


def _make_zip_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content.encode("utf-8"))
    return buf.getvalue()


class TestPipeline(unittest.TestCase):
    def test_keyword_filtering_include_and_exclude(self) -> None:
        # 배당성장주 핵심 공시는 통과
        self.assertTrue(cs.is_target_disclosure("현금ㆍ현물배당 결정"))
        self.assertTrue(cs.is_target_disclosure("주요사항보고서(자기주식취득결정)"))
        self.assertTrue(cs.is_target_disclosure("주식소각 결정"))
        self.assertTrue(cs.is_target_disclosure("연결재무제표기준영업(잠정)실적(공정공시)"))
        self.assertTrue(cs.is_target_disclosure("매출액또는손익구조30%(대규모법인은15%)이상변경"))
        self.assertTrue(cs.is_target_disclosure("기업가치 제고 계획(안내공시)"))
        self.assertTrue(cs.is_target_disclosure("밸류업 프로그램 이행현황"))
        self.assertTrue(cs.is_target_disclosure("분기보고서 (2026.09)"))
        self.assertTrue(cs.is_target_disclosure("반기보고서 (2026.06)"))
        self.assertTrue(cs.is_target_disclosure("사업보고서 (2025.12)"))

        # 제외 키워드는 무조건 차단 (포함 키워드가 같이 섞여 있어도 제외 우선)
        self.assertFalse(cs.is_target_disclosure("임원ㆍ주요주주특정증권등소유상황보고서"))
        self.assertFalse(cs.is_target_disclosure("임원·주요주주특정증권등소유상황보고서"))
        self.assertFalse(cs.is_target_disclosure("주식등의대량보유상황보고서(일반)"))
        self.assertFalse(cs.is_target_disclosure("의결권대리행사권유참고서류"))
        self.assertFalse(cs.is_target_disclosure("의결권대리행사(배당 관련)"))
        self.assertFalse(cs.is_target_disclosure("기업설명회(IR)개최(안내공시)"))
        self.assertFalse(cs.is_target_disclosure("현금ㆍ현물배당결정(자회사의 주요경영사항)"))
        self.assertFalse(cs.is_target_disclosure("현금ㆍ현물배당을위한주주명부폐쇄(기준일)결정"))
        self.assertFalse(cs.is_target_disclosure("주요사항보고서(상각형조건부자본증권발행결정)"))
        self.assertFalse(cs.is_target_disclosure("자기주식취득결과보고서"))

        # 무관한 공시 차단 ('IR' 영단어 오탐 포함)
        self.assertFalse(cs.is_target_disclosure("채무보증결정"))
        self.assertFalse(cs.is_target_disclosure("First quarter notice"))

    def test_corp_code_zip_in_memory_parsing(self) -> None:
        xml_body = """<?xml version="1.0" encoding="UTF-8"?>
        <result>
          <list>
            <corp_code>00126380</corp_code>
            <corp_name>삼성전자</corp_name>
            <stock_code>005930</stock_code>
          </list>
          <list>
            <corp_code>00139214</corp_code>
            <corp_name>삼성화재해상보험</corp_name>
            <stock_code>000810</stock_code>
          </list>
          <list>
            <corp_code>99999999</corp_code>
            <corp_name>비상장법인</corp_name>
            <stock_code> </stock_code>
          </list>
        </result>"""
        zip_bytes = _make_zip_bytes({"CORPCODE.xml": xml_body})
        mapping = cs.parse_corp_code_zip(zip_bytes)
        self.assertEqual(mapping, {"005930": "00126380", "000810": "00139214"})

    def test_document_zip_in_memory_text_extract(self) -> None:
        zip_bytes = _make_zip_bytes(
            {"main.xml": "<html><body><style>.x{color:red}</style><p>1주당 배당금 19,000원 결정</p></body></html>"}
        )
        extracted = cs.extract_text_from_document_zip(zip_bytes)
        self.assertIn("1주당 배당금 19,000원 결정", extracted)
        self.assertNotIn("color:red", extracted)

    def test_dart_status_013_is_empty_not_error(self) -> None:
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_resp.json.return_value = {"status": "013", "message": "조회된 데이타가 없습니다."}

        fake_requests = mock.MagicMock()
        fake_requests.get.return_value = fake_resp

        with mock.patch.object(cs, "requests", fake_requests):
            rows = cs.fetch_dart_disclosures("dummy-key", "00126380", "20260901", "20261201")
        self.assertEqual(rows, [])

    def test_deduplication_sorting_and_300_cap(self) -> None:
        existing = [
            {
                "rcept_no": "20261201000001",
                "stock_name": "삼성화재",
                "stock_code": "000810",
                "rcept_dt": "2026-12-01",
                "report_nm": "현금ㆍ현물배당 결정",
                "category": "배당",
                "sentiment": "호재",
                "summary": ["기존 요약 1", "기존 요약 2", "기존 요약 3"],
                "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261201000001",
            }
        ]
        # 동일 rcept_no는 덮어쓰지 않고 중복 제거, 신규 305건 추가 시 300건 상한 및 최신순 정렬
        new_items = [
            {
                "rcept_no": "20261201000001",
                "stock_name": "삼성화재",
                "stock_code": "000810",
                "rcept_dt": "2026-12-01",
                "report_nm": "중복 공시",
                "category": "기타",
                "sentiment": "주의",
                "summary": ["덮어쓰면 안됨"],
                "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261201000001",
            }
        ]
        for i in range(305):
            day = (i % 28) + 1
            month = ((i // 28) % 12) + 1
            new_items.append(
                {
                    "rcept_no": f"2026{month:02d}{day:02d}{i:06d}",
                    "stock_name": "메리츠금융지주",
                    "stock_code": "138040",
                    "rcept_dt": f"2026-{month:02d}-{day:02d}",
                    "report_nm": "주식소각 결정",
                    "category": "자사주",
                    "sentiment": "호재",
                    "summary": ["요약 1", "요약 2", "요약 3"],
                    "url": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo=2026{month:02d}{day:02d}{i:06d}",
                }
            )

        merged, added = cs.merge_and_trim_items(existing, new_items, max_items=300)
        self.assertEqual(added, 305)
        self.assertEqual(len(merged), 300)
        # rcept_dt 내림차순 정렬 확인
        dates = [it["rcept_dt"] for it in merged]
        self.assertEqual(dates, sorted(dates, reverse=True))
        # 기존 항목이 유지되었는지 확인
        kept = [it for it in merged if it["rcept_no"] == "20261201000001"]
        if kept:
            self.assertEqual(kept[0]["summary"][0], "기존 요약 1")

    def test_gemini_fallback_without_api_key(self) -> None:
        res = cs.summarize_with_gemini(
            stock_name="삼성화재",
            report_nm="현금ㆍ현물배당 결정",
            rcept_dt="2026-12-01",
            api_key="",
        )
        self.assertEqual(res["category"], "배당")
        self.assertEqual(res["sentiment"], "중립")
        self.assertEqual(res["summary"], cs.FALLBACK_SUMMARY)

    def test_rule_based_summarizer_without_gemini_api(self) -> None:
        dividend_body = (
            "1. 배당구분 분기배당 3. 1주당 배당금(원) 보통주식 4,601 종류주식 4,601 "
            "4. 시가배당률(%) 보통주식 1.7 종류주식 2.2 "
            "5. 배당금총액(원) 30,003,024,457,217 6. 배당기준일 2026-09-30 7. 배당금지급 예정일자 2026-11-27"
        )
        res_div = cs.summarize_with_gemini(
            stock_name="삼성전자",
            report_nm="현금ㆍ현물배당결정",
            rcept_dt="2026-10-29",
            body_text=dividend_body,
            api_key="",
        )
        self.assertEqual(res_div["category"], "배당")
        self.assertEqual(res_div["sentiment"], "호재")
        self.assertEqual(len(res_div["summary"]), 3)
        self.assertIn("4,601원", res_div["summary"][0])
        self.assertIn("30.00조원", res_div["summary"][1])
        self.assertIn("2026-09-30", res_div["summary"][2])

        burn_body = (
            "1. 소각할 주식의 종류와 수 보통주식 (주) 1,291,274 종류주식 (주) 1,214,332 "
            "4. 소각예정금액(원) 789,137,013,100 6. 소각할 주식의 취득방법 기취득 자기주식 "
            "7. 소각 예정일 2026-08-31"
        )
        res_burn = cs.summarize_rule_based("주식소각결정", burn_body)
        self.assertEqual(res_burn["category"], "자사주")
        self.assertEqual(res_burn["sentiment"], "호재")
        self.assertIn("1,291,274주", res_burn["summary"][0])
        self.assertIn("7,891.4억원", res_burn["summary"][1])

    def test_schema_validation_and_no_personal_asset_fields(self) -> None:
        required_keys = {
            "rcept_no",
            "stock_name",
            "stock_code",
            "rcept_dt",
            "report_nm",
            "category",
            "sentiment",
            "summary",
            "url",
        }
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "research.json"
            exit_code = cs.main(["--mock", "--output", str(out_path)])
            self.assertEqual(exit_code, 0)

            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertIn("updated_at", data)
            self.assertIn("items", data)
            self.assertEqual(len(data["items"]), 3)

            for item in data["items"]:
                self.assertEqual(set(item.keys()), required_keys)
                self.assertIn(item["category"], cs.ALLOWED_CATEGORIES)
                self.assertIn(item["sentiment"], cs.ALLOWED_SENTIMENTS)
                self.assertIsInstance(item["summary"], list)
                self.assertGreaterEqual(len(item["summary"]), 1)
                self.assertTrue(item["url"].startswith("https://"))
                self.assertFalse(cs.FORBIDDEN_PERSONAL_KEYS.intersection(item.keys()))

    def test_colab_drive_bundle_integration_and_privacy(self) -> None:
        watchlist = [
            {"name": "삼성전자우", "stock_code": "005935", "dart_stock_code": "005930", "sector": "IT/반도체"},
            {"name": "삼성화재", "stock_code": "000810", "dart_stock_code": "000810", "sector": "금융/보험"},
        ]
        fake_bundle = {
            "005930": {
                "ticker": "005930",
                "name": "삼성전자",
                "role": "보유중",  # 개인 포지션 정보 — 결과에 절대 들어가면 안 됨
                "as_of": "2026-12-01",
                "docs": [
                    {
                        "source_type": "DART공시",
                        "date": "2026-10-29",
                        "title": "현금ㆍ현물배당결정",
                        "ref": "20261029800101",
                        "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261029800101",
                        "text": "1주당 배당금 361원 결정",
                    },
                    {
                        "source_type": "DART공시",
                        "date": "2026-10-28",
                        "title": "임원ㆍ주요주주특정증권등소유상황보고서",
                        "ref": "20261028800999",
                        "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261028800999",
                        "text": "제외 대상 공시",
                    },
                    {
                        "source_type": "공식IR(자동)",
                        "date": "2026-12-01",
                        "title": "2026_3Q_conference_kor.pdf",
                        "ref": "https://images.samsung.com/kdp/ir/events/2026/2026_3Q_conference_kor.pdf",
                        "url": "https://images.samsung.com/kdp/ir/events/2026/2026_3Q_conference_kor.pdf",
                        "text": "3분기 실적발표 IR 요약 원문",
                    },
                ],
            },
            "999999": {
                "ticker": "999999",
                "name": "비공개종목",
                "role": "보유중",
                "docs": [
                    {
                        "source_type": "DART공시",
                        "date": "2026-11-01",
                        "title": "현금ㆍ현물배당결정",
                        "ref": "20261101000001",
                        "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261101000001",
                        "text": "watchlist에 없으므로 기본 제외되어야 함",
                    }
                ],
            },
        }

        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp) / "qualitative_raw_bundle_latest.json.gz"
            with gzip.open(bundle_path, "wt", encoding="utf-8") as f:
                json.dump(fake_bundle, f, ensure_ascii=False)

            with mock.patch.dict("os.environ", {"GEMINI_API_KEY": ""}, clear=False):
                # 기존 rcept_no 1건이 이미 존재한다고 가정 -> 중복 건너뛰기 검증
                items = cs.collect_from_bundle(
                    bundle_path=bundle_path,
                    watchlist=watchlist,
                    existing_ids={"20261029800101"},
                    all_bundle_stocks=False,
                    sleep_sec=0.0,
                )

            # 005930의 기존 DART 공시(중복)와 제외 공시는 빠지고, 공식IR 1건만 삼성전자우(005935)로 매핑
            self.assertEqual(len(items), 1)
            ir_item = items[0]
            self.assertEqual(ir_item["stock_name"], "삼성전자우")
            self.assertEqual(ir_item["stock_code"], "005935")
            self.assertTrue(ir_item["rcept_no"].startswith("IR-20261201-"))
            self.assertNotIn("role", ir_item)

    def test_screener_watchlist_auto_selection_html_and_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            # 1) HTML 기반 테스트 (비금융 6개 + 금융 6개 + 미부합 999)
            candidates = []
            for i in range(1, 7):
                candidates.append(
                    {
                        "name": f"비금융{i}",
                        "ticker": f"10000{i}",
                        "sector": "일반",
                        "isFin": False,
                        "alphaRank": i * 2 - 1,
                    }
                )
                candidates.append(
                    {
                        "name": f"금융{i}",
                        "ticker": f"20000{i}",
                        "sector": "은행",
                        "isFin": True,
                        "alphaRank": i * 2,
                    }
                )
            candidates.append(
                {
                    "name": "제외후보",
                    "ticker": "999999",
                    "sector": "일반",
                    "isFin": False,
                    "alphaRank": 999,
                }
            )
            html_file = tmp_dir / "screener_mobile_latest.html"
            html_file.write_text(
                "<script>\nconst DATA = "
                + json.dumps({"holdings": [{"name": "비밀보유"}], "candidates": candidates}, ensure_ascii=False)
                + ";\n</script>",
                encoding="utf-8",
            )

            out_watchlist = tmp_dir / "watchlist.json"
            rc = cs.main(
                [
                    "--sync-watchlist",
                    str(tmp_dir),
                    "--sync-watchlist-only",
                    "--watchlist",
                    str(out_watchlist),
                ]
            )
            self.assertEqual(rc, 0)
            selected = json.loads(out_watchlist.read_text(encoding="utf-8"))
            self.assertEqual(len(selected), 10)
            self.assertEqual([s["name"] for s in selected[:5]], [f"비금융{i}" for i in range(1, 6)])
            self.assertEqual([s["name"] for s in selected[5:]], [f"금융{i}" for i in range(1, 6)])
            for row in selected:
                self.assertEqual(set(row.keys()), {"name", "stock_code", "dart_stock_code", "sector"})

            # 2) CSV 기반 테스트 (금융 6 + 비금융 6 + 부분 부합 1)
            csv_file = tmp_dir / "screener_candidates_2026-12-05.csv"
            headers = [
                "구분",
                "종목명",
                "티커",
                "업종",
                "종합",
                "생존DNA",
                "PER",
                "PBR",
                "밸류할인",
                "배당률(FY)",
                "환원수익률",
                "변동성",
                "유동성",
                "체크포인트",
                "분기실적",
            ]
            rows_csv = [",".join(headers)]
            for i in range(1, 7):
                rows_csv.append(
                    f"신규,비금CSV{i},30000{i},일반,원칙 부합,통과,{5+i},{0.5+i*0.1:.1f},+20%,5.0%,{9-i:.1f}%,{25+i}%,양호,-,양호"
                )
                rows_csv.append(
                    f"보유중,금융CSV{i},40000{i},은행,원칙 부합*,통과,{4+i},{0.4+i*0.1:.1f},+10%,5.0%,{9-i:.1f}%,{25+i}%,양호,-,양호"
                )
            rows_csv.append("신규,부분탈락,555555,일반,부분 부합,통과,5,0.5,+30%,8.0%,8.0%,20%,양호,-,양호")
            csv_file.write_text("\n".join(rows_csv) + "\n", encoding="utf-8-sig")

            csv_selected = cs.select_watchlist_from_screener(csv_file, fin_count=5, nonfin_count=5)
            self.assertEqual(len(csv_selected), 10)
            self.assertEqual(sum(1 for x in csv_selected if x["sector"].startswith("비금융")), 5)
            self.assertEqual(sum(1 for x in csv_selected if x["sector"].startswith("금융")), 5)
            self.assertNotIn("부분탈락", [x["name"] for x in csv_selected])

    def test_analyst_report_formatting_and_noise_pruning(self) -> None:
        detail = {
            "researchContent": {
                "itemCode": "055550",
                "itemName": "신한지주",
                "researchId": 97175,
                "title": "3Q26 Review: 연간 목표달성에 따른 결산배당금 상향 기대",
                "brokerName": "교보증권",
                "writeDate": "2026-10-28",
                "opinion": "Buy",
                "goalPrice": 134000,
                "priceAtWriteDate": 85800,
                "attachUrl": "https://stock.pstatic.net/stock-research/company/62/sample.pdf",
                "content": (
                    "<p><strong>3Q26 연결당기순이익 1조5,846억원, YoY 11.3%↑</strong></p>"
                    "<p>견조한 이자이익 증가와 주주환원 확대 기조가 지속되고 있습니다.</p>"
                ),
            }
        }
        item = cs.format_analyst_report_item("신한지주", "055550", detail)
        self.assertIsNotNone(item)
        assert item is not None
        self.assertEqual(item["rcept_no"], "RPT-97175")
        self.assertEqual(item["category"], "IR")
        self.assertEqual(item["sentiment"], "호재")
        self.assertIn("교보증권", item["report_nm"])
        self.assertIn("134,000원", item["summary"][0])
        self.assertIn("+56.2%", item["summary"][0])
        self.assertEqual(len(item["summary"]), 3)

        kept, removed = cs.prune_noise_items(
            [
                {"rcept_no": "20261130000111", "report_nm": "기업설명회(IR)개최(안내공시)"},
                {"rcept_no": "20261125000222", "report_nm": "현금ㆍ현물배당결정(자회사의 주요경영사항)"},
                {"rcept_no": "20261029000333", "report_nm": "현금ㆍ현물배당결정"},
                item,
            ]
        )
        self.assertEqual(removed, 2)
        self.assertEqual(len(kept), 2)
        self.assertEqual([k["rcept_no"] for k in kept], ["20261029000333", "RPT-97175"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
