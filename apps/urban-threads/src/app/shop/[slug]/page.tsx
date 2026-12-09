
import { Suspense } from "react";
import Link from "next/link";
import { notFound } from "next/navigation";
import { AddToCartButton } from "@/components/storefront/product-actions";
import { getProduct } from "@/lib/store-api";

type Props = {
  params: Promise<{ slug: string }>;
};

/**
 * Keep product-specific SEO metadata.
 * The route content also depends on the same runtime product data.
 */
export async function generateMetadata({ params }: Props) {
  const { slug } = await params;
  const product = await getProduct(slug).catch(() => null);

  return {
    title: product?.name ?? "Product",
    description:
      product?.description ?? "Urban Threads demo product.",
  };
}

async function ProductContent({ params }: Props) {
  const { slug } = await params;
  const product = await getProduct(slug).catch(() => null);

  if (!product) {
    notFound();
  }

  return (
    <section className="page-wrap product-detail-page">
      <Link href="/shop" className="back-link">
        ← Back to collection
      </Link>

      <div className="product-detail-grid">
        <div className="product-detail-art">
          {product.image_url ? (
            <img
              src={product.image_url}
              alt={product.name}
            />
          ) : (
            <div className="art-placeholder art-tone-2">
              <span>{product.category_name}</span>
              <strong>{product.name}</strong>
              <small>{product.sku}</small>
            </div>
          )}
        </div>

        <div className="product-detail-info">
          <p className="eyebrow">
            {product.category_name} · {product.sku}
          </p>

          <h1 className="page-title">{product.name}</h1>

          <p className="product-detail-price">
            {product.currency}{" "}
            {Number(product.price).toLocaleString("en-BD", {
              minimumFractionDigits: 2,
            })}
          </p>

          <p className="product-detail-description">
            {product.description}
          </p>

          <div className="stock-line">
            <span
              className={
                product.in_stock
                  ? "stock-dot"
                  : "stock-dot stock-dot-off"
              }
            />

            {product.in_stock
              ? `${product.available_quantity} available in the demo catalogue`
              : "Currently unavailable"}
          </div>

          <AddToCartButton product={product} />

          <div className="detail-note">
            <strong>Made clear.</strong>
            <p>
              Prices and availability are returned by the Urban Threads
              business API. Your bag is a local demo cart; checkout
              revalidates all data on the server.
            </p>
          </div>

          {Object.keys(product.attributes).length > 0 && (
            <div className="attribute-list">
              {Object.entries(product.attributes).map(
                ([key, value]) => (
                  <div key={key}>
                    <span>{key.replaceAll("_", " ")}</span>
                    <strong>{String(value)}</strong>
                  </div>
                ),
              )}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

function ProductFallback() {
  return (
    <section
      className="page-wrap product-detail-page"
      aria-busy="true"
    >
      <Link href="/shop" className="back-link">
        ← Back to collection
      </Link>

      <div className="api-state" role="status">
        <strong>Loading product...</strong>
        <p>
          Retrieving product details and availability from Urban Threads.
        </p>
      </div>
    </section>
  );
}

export default function ProductPage({ params }: Props) {
  return (
    <Suspense fallback={<ProductFallback />}>
      <ProductContent params={params} />
    </Suspense>
  );
}
