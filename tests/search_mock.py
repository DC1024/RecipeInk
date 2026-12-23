"""Synthetic responses for offline development. Excluded from the application image."""
import json

import httpx


def variant(name="冰拿铁", label="经典版"):
    return dict(variant_label=label, doc=dict(
        schema_version=1, name=name, category="coffee", base_servings=1, tags=["milk", "iced"],
        ingredients=[dict(name="鲜奶", amount="150", unit="ml"), dict(name="浓缩咖啡", amount=36, unit="g")],
        steps=[dict(seq=1, text="加冰，倒入鲜奶和浓缩咖啡。")]))


def reply(rows, **extra):
    content = rows if isinstance(rows, str) else json.dumps(rows, ensure_ascii=False)
    return httpx.Response(200, json=dict(choices=[dict(message=dict(content=content))], **extra))


def public(rid="11475"):
    return {"idDrink": rid, "strDrink": "Godfather", "strMeasure1": "35 ml", "strIngredient1": "Scotch",
            "strIngredient2": "Amaretto", "strMeasure2": "35 ml", "strGlass": "Old-fashioned glass",
            "strInstructions": "Pour over ice and stir until chilled."}


class Simulator:
    def __init__(self):
        self.requests = []
        self.override = None
        self.transport = httpx.MockTransport(self.respond)

    def respond(self, request):
        self.requests.append(request)
        if self.override:
            return self.override(request)
        if request.url.host == "www.thecocktaildb.com":
            if request.url.path.endswith("/search.php"):
                rows = [{"idDrink": "11475"}] if request.url.params["s"] == "Godfather" else None
                return httpx.Response(200, json={"drinks": rows})
            assert request.url.path.endswith("/lookup.php")
            return httpx.Response(200, json={"drinks": [public()]})
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "recipe-test"}, {"id": "barista"}]})
        assert request.url.path.endswith("/chat/completions")
        task = json.loads(request.content)["messages"][-1]["content"]
        if task == "Reply only OK.":
            return reply("OK")
        name = json.loads(task)["query"]
        if name == "timeout":
            raise httpx.ReadTimeout("mock timeout")
        if name == "empty":
            return reply([])
        if name == "invalid":
            return reply("no JSON")
        second = variant("燕麦冰拿铁", "燕麦奶版")
        second["doc"]["ingredients"][0]["name"] = "燕麦奶"
        second["doc"]["steps"][0]["text"] = "加冰，注入燕麦奶与咖啡。"
        return reply([variant(), second])

