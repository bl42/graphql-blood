"""Build the documented SDL server in the scratch package created by consumer.sh."""
import http.client
import json
import re
import subprocess as sp
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from configured import port, ready


def build(source, number, binary="store"):
    Path("main.blood").write_text(source.replace("port: 4000", f"port: {number}"))
    sp.run(["blood", "build", "consumer.main", "--release", "-o", binary], check=True)


def check(number, standard, middleware, i):
    text = f"  desk-{i}  "
    invalid = i % 10 == 0
    denied = middleware and i % 10 in (1, 2)
    label = "" if middleware and not denied else " label"
    query = 'query($text:String!){variable:length(text:$text) literal:length(text:"  desk  ")' + label + "}"
    body = json.dumps({"query": query, "variables": {"text": 42 if invalid else text}})
    conn = http.client.HTTPConnection("127.0.0.1", number, timeout=5)
    try:
        conn.request("POST", "/graphql", body, {"Content-Type": "application/json"})
        reply = conn.getresponse()
        result = json.load(reply)
        if invalid or denied:
            assert reply.status == (400 if invalid else 403), result
            code = "BAD_USER_INPUT" if invalid else "FORBIDDEN"
            assert result["errors"][0]["extensions"]["code"] == code, result
        else:
            expected = {"variable": len(text if standard else text.strip()), "literal": 8}
            if label:
                expected["label"] = "  desk  " if standard else "desk"
            assert reply.status == 200 and result == {"data": expected}, result
    finally:
        conn.close()


def main():
    guide = Path(__file__).resolve().parents[1] / "design/scalar-coercion/README.md"
    blocks = re.findall(r"```blood\n(.*?)```", guide.read_text(), re.S)
    example = "namespace consumer\n" + blocks[0] + blocks[2]
    for preset in ("Production", "Development", "Production.WithMiddleware", "Development.WithMiddleware", "Standard"):
        standard = preset == "Standard"
        middleware = preset.endswith(".WithMiddleware")
        if standard:
            source = example.replace("store_scalars.Provider", "graphql.ScalarCodecs.Standard")
        else:
            source = example.replace("graphql.Production,", f"graphql.{preset},")
        if middleware:
            source = source.replace("graphql.Execution.Sdl(sdl)",
                                    'graphql.ExecutionScope.Sdl(sdl), graphql.ExecutionScope.AllowRoots(["length"], [])')
        number = port()
        build(source, number)
        process = sp.Popen(["./store"])
        try:
            ready(process, number)
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(lambda i: check(number, standard, middleware, i), range(60)))
            if standard:
                # Occupy the port so an attempted bind would raise an I/O error.
                build(example.replace('name: "String"', 'name: "Missing"'), number, "invalid")
                bad = sp.run(["./invalid"], capture_output=True, text=True, timeout=5)
                assert bad.returncode and "graphql.SchemaError" in bad.stderr, bad
        finally:
            process.terminate()
            process.wait(timeout=5)
    print("Scalar providers: 300 checked requests on five SDL listeners; invalid policy rejected before bind")


if __name__ == "__main__":
    main()
