import { test } from "node:test";
import assert from "node:assert/strict";
import { installPage } from "./fake-dom.ts";
import { qrNode, showQr } from "../js/qr-svg.ts";

installPage([]);
const QR = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 33 33"><path d="M0 0h1v1z" fill="#000"/><g><rect width="1" height="1"/></g></svg>';

test("a QR drawn by the server comes back as an svg node with its children", () => {
  const node = qrNode(QR);
  assert.equal(node?.localName, "svg");
  assert.equal(node?.getAttribute("viewBox"), "0 0 33 33");
  assert.deepEqual([...(node?.children ?? [])].map((c) => c.localName), ["path", "g"]);
});

const SVG_NS = "http://www.w3.org/2000/svg";

test("a QR with no xmlns (as segno draws it) still becomes an SVG element, children too", () => {
  const node = qrNode('<svg viewBox="0 0 33 33" class="segno"><path d="M0 0h1v1z"/></svg>');
  assert.equal(node?.namespaceURI, SVG_NS);
  assert.equal(node?.children[0]?.namespaceURI, SVG_NS);
});

test("a QR that has its xmlns keeps it", () => {
  assert.equal(qrNode(QR)?.namespaceURI, SVG_NS);
});

const hostile: Record<string, string> = {
  "a script element": '<svg><script>alert(1)</script></svg>',
  "a script element deep inside": '<svg><g><g><SCRIPT>x</SCRIPT></g></g></svg>',
  "a foreignObject": '<svg><foreignObject><div>hi</div></foreignObject></svg>',
  "an event attribute": '<svg onload="alert(1)"><path d="M0 0"/></svg>',
  "an event attribute in capitals on a child": '<svg><path d="M0 0" ONCLICK="x()"/></svg>',
  "a javascript: link": '<svg><a href="javascript:alert(1)"><path d="M0 0"/></a></svg>',
  "a javascript: link with a space and capitals": '<svg><a xlink:href=" JavaScript:alert(1)"><path d="M0 0"/></a></svg>',
  "a javascript: link a browser reads through a tab": '<svg><a href="java&#9;script:alert(1)"><path/></a></svg>'.replace("&#9;", "\t"),
  "a data: link": '<svg><a href="data:text/html;base64,PHNjcmlwdD4="><path d="M0 0"/></a></svg>',
  "a data: link in capitals with a newline": '<svg><a xlink:href="DA\nTA:text/html,x"><path d="M0 0"/></a></svg>',
  "a vbscript: link": '<svg><a href="vbscript:msgbox(1)"><path d="M0 0"/></a></svg>',
  "a vbscript: link with a space and capitals": '<svg><a href=" VBScript:x"><path d="M0 0"/></a></svg>',
  "an animation that sets a data: link": '<svg><a><set attributeName="href" to="data:text/html,x"/></a></svg>',
  "an animation that sets a javascript: link": '<svg><a><set attributeName="href" to="javascript:alert(1)"/></a></svg>',
  "a parse error": "<svg><path",
  "something that is not an svg": "<div>hello</div>",
  "nothing": "",
};
for (const [name, markup] of Object.entries(hostile)) {
  test(`an SVG with ${name} is refused`, () => {
    assert.equal(qrNode(markup), null);
  });
}

test("showQr puts the node in the target and replaces what was there", () => {
  const target = installPage(["qr"]).el("qr");
  target.append("old");
  showQr(target as unknown as HTMLElement, QR);
  assert.equal(target.children.length, 1);
  assert.equal(target.children[0]?.tagName, "svg");
  assert.equal(target.textContent, "");
});

test("showQr leaves the target empty for a hostile SVG", () => {
  const target = installPage(["qr"]).el("qr");
  target.append("old");
  showQr(target as unknown as HTMLElement, hostile["a script element"] ?? "");
  assert.deepEqual(target.nodes, []);
});

test("no code clears the target without parsing: Chrome's error document carries an inline style the CSP blocks", () => {
  const real = globalThis.DOMParser;
  let parsed = 0;
  globalThis.DOMParser = class {
    parseFromString(markup: string, type: DOMParserSupportedType): Document {
      parsed++;
      return new real().parseFromString(markup, type);
    }
  } as typeof DOMParser;
  const cleared: unknown[][] = [];
  showQr({ replaceChildren: (...nodes: unknown[]) => void cleared.push(nodes) } as unknown as HTMLElement, "");
  globalThis.DOMParser = real;
  assert.deepEqual(cleared, [[]]);
  assert.equal(parsed, 0);
});
