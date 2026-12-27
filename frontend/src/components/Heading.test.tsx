import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Heading, HeadingsDown } from "./Heading";

describe("Heading", () => {
  it("draws its own level where nothing is above it, and keeps what it was given", () => {
    expect(renderToStaticMarkup(<Heading level={1} id="top" className="big">Title</Heading>)).toBe('<h1 id="top" class="big">Title</h1>');
    expect(renderToStaticMarkup(<Heading level={3}>Part</Heading>)).toBe("<h3>Part</h3>");
  });

  it("draws one level down for each HeadingsDown above it, so a page keeps its outline as a section", () => {
    const page = <><Heading level={1}>Page</Heading><Heading level={2}>Part</Heading><Heading level={3}>Detail</Heading></>;
    expect(renderToStaticMarkup(<HeadingsDown>{page}</HeadingsDown>)).toBe("<h2>Page</h2><h3>Part</h3><h4>Detail</h4>");
    expect(renderToStaticMarkup(<HeadingsDown><HeadingsDown>{page}</HeadingsDown></HeadingsDown>)).toBe("<h3>Page</h3><h4>Part</h4><h5>Detail</h5>");
  });

  it("never draws below the sixth level", () => {
    const deep = <HeadingsDown><HeadingsDown><HeadingsDown><Heading level={4}>Deep</Heading></HeadingsDown></HeadingsDown></HeadingsDown>;
    expect(renderToStaticMarkup(deep)).toBe("<h6>Deep</h6>");
  });
});
