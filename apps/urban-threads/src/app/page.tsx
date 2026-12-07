
import { Suspense } from "react";
import Link from "next/link";
import { ProductCard } from "@/components/storefront/product-card";
import { getProducts, type ProductPage } from "@/lib/store-api";

async function loadProducts(): Promise<ProductPage | null> {
  try {
    return await getProducts();
  } catch {
    return null;
  }
}

/**
 * This component owns the uncached catalogue request.
 * Its parent Suspense boundary allows the rest of the
 * homepage to render while the API request is pending.
 */
async function FeaturedCollection() {
  const page = await loadProducts();
  const products = page?.results ?? [];

  return (
    <section className="section-wrap collection-section">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Curated for the week</p>
          <h2 className="section-title">The current collection</h2>
        </div>

        <Link className="underlined-link" href="/shop">
          View all products ↗
        </Link>
      </div>

      {!page && (
        <div className="api-state">
          <strong>Store API not connected</strong>
          <p>
            Start the Urban Threads business API and refresh this page.
            Product cards are loaded from the actual demo catalogue,
            not hardcoded samples.
          </p>
        </div>
      )}

      {page && products.length === 0 && (
        <div className="api-state">
          <strong>The catalogue is empty</strong>
          <p>
            Run the Django <code>seed_demo</code> command to load
            synthetic product records.
          </p>
        </div>
      )}

      <div className="product-grid">
        {products.slice(0, 4).map((product, index) => (
          <ProductCard
            key={product.id}
            product={product}
            index={index}
          />
        ))}
      </div>
    </section>
  );
}

function CollectionFallback() {
  return (
    <section
      className="section-wrap collection-section"
      aria-busy="true"
    >
      <div className="section-heading">
        <div>
          <p className="eyebrow">Curated for the week</p>
          <h2 className="section-title">The current collection</h2>
        </div>

        <Link className="underlined-link" href="/shop">
          View all products ↗
        </Link>
      </div>

      <div className="api-state" role="status">
        <strong>Loading collection...</strong>
        <p>Fetching the latest products from Urban Threads.</p>
      </div>
    </section>
  );
}

export default function HomePage() {
  return (
    <>
      <section className="hero-section">
        <div className="hero-copy">
          <p className="eyebrow">
            The new everyday · Urban Threads
          </p>

          <h1>
            Wear what
            <br />
            <em>moves you.</em>
          </h1>

          <p className="hero-description">
            Considered essentials, easy layers and everyday pieces
            designed to work with your life.
          </p>

          <div className="hero-actions">
            <Link className="button button-light" href="/shop">
              Explore the collection <span>↗</span>
            </Link>

            <Link className="hero-text-link" href="/track-order">
              Track a demo order
            </Link>
          </div>

          <div className="hero-footnote">
            <span className="demo-dot" />
            Fictional retail environment · Synthetic demo data
          </div>
        </div>

        <div
          className="hero-art"
          aria-label="Editorial fashion illustration placeholder"
        >
          <div className="hero-art-shape hero-art-shape-one" />
          <div className="hero-art-shape hero-art-shape-two" />

          <div className="hero-art-label">
            UT / 01
            <br />
            DAILY FORM
          </div>

          <div className="hero-art-caption">
            A quieter kind
            <br />
            of statement.
          </div>
        </div>
      </section>

      <section className="section-wrap category-strip">
        <div>
          <p className="eyebrow">Built for your everyday</p>
          <h2 className="section-title">
            Less noise. Better pieces.
          </h2>
        </div>

        <div className="category-links">
          <Link href="/shop?search=tee">
            T-shirts <span>↗</span>
          </Link>

          <Link href="/shop?search=shirt">
            Shirts <span>↗</span>
          </Link>

          <Link href="/shop?search=outerwear">
            Outerwear <span>↗</span>
          </Link>

          <Link href="/shop?search=denim">
            Bottoms <span>↗</span>
          </Link>
        </div>
      </section>

      <Suspense fallback={<CollectionFallback />}>
        <FeaturedCollection />
      </Suspense>

      <section className="editorial-banner">
        <div>
          <p className="eyebrow">
            The Urban Threads point of view
          </p>

          <h2>
            Make room for
            <br />
            <em>what matters.</em>
          </h2>
        </div>

        <p>
          Good design earns its place. We start with useful shapes,
          comfortable fabrics and details that do not need to shout.
        </p>

        <Link href="/shop" className="button button-dark">
          Find your fit
        </Link>
      </section>
    </>
  );
}
