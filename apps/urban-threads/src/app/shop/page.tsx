
import { Suspense } from "react";
import Link from "next/link";
import { ProductCard } from "@/components/storefront/product-card";
import { getProducts } from "@/lib/store-api";

type Props = {
  searchParams: Promise<{
    search?: string;
    category?: string;
  }>;
};

async function ShopContent({ searchParams }: Props) {
  const {
    search = "",
    category = "",
  } = await searchParams;

  let page = null;
  let failed = false;

  try {
    page = await getProducts(search, category);
  } catch {
    failed = true;
  }

  return (
    <section className="page-wrap collection-page">
      <div className="page-heading-row">
        <div>
          <p className="eyebrow">Discover Urban Threads</p>
          <h1 className="page-title">The collection</h1>
          <p className="muted-copy">
            Every piece shown here comes from the live synthetic
            commerce catalogue.
          </p>
        </div>

        <span className="demo-pill">DEMO CATALOGUE</span>
      </div>

      <form className="catalog-search" action="/shop">
        <label htmlFor="catalog-search">Find a piece</label>

        <input
          id="catalog-search"
          name="search"
          defaultValue={search}
          placeholder="Search tees, shirts, denim…"
        />

        {category && (
          <input
            type="hidden"
            name="category"
            value={category}
          />
        )}

        <button className="button button-dark" type="submit">
          Search
        </button>

        {(search || category) && (
          <Link className="text-button" href="/shop">
            Clear
          </Link>
        )}
      </form>

      {failed && (
        <div className="api-state">
          <strong>Catalogue unavailable</strong>
          <p>
            Check that the Django business API is running on port 8001.
          </p>
        </div>
      )}

      {!failed && page?.results.length === 0 && (
        <div className="api-state">
          <strong>No matching products</strong>
          <p>Try a different search term.</p>
        </div>
      )}

      <div className="product-grid">
        {page?.results.map((product, index) => (
          <ProductCard
            key={product.id}
            product={product}
            index={index}
          />
        ))}
      </div>

      <p className="result-count">
        {page?.count ?? 0} products in the synthetic catalogue
      </p>
    </section>
  );
}

function ShopFallback() {
  return (
    <section
      className="page-wrap collection-page"
      aria-busy="true"
    >
      <div className="page-heading-row">
        <div>
          <p className="eyebrow">Discover Urban Threads</p>
          <h1 className="page-title">The collection</h1>
          <p className="muted-copy">
            Loading the latest synthetic product catalogue.
          </p>
        </div>

        <span className="demo-pill">DEMO CATALOGUE</span>
      </div>

      <div className="api-state" role="status">
        <strong>Loading products...</strong>
        <p>Fetching products and applying catalogue filters.</p>
      </div>
    </section>
  );
}

export default function ShopPage({ searchParams }: Props) {
  return (
    <Suspense fallback={<ShopFallback />}>
      <ShopContent searchParams={searchParams} />
    </Suspense>
  );
}
