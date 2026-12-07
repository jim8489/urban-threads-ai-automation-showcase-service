import Link from "next/link";
export default function NotFound() { return <section className="empty-state page-wrap"><p className="eyebrow">404 · Not found</p><h1 className="page-title">This piece is not here.</h1><p>The product or page may have moved in the demo catalogue.</p><Link className="button button-dark" href="/shop">Back to the collection</Link></section>; }
