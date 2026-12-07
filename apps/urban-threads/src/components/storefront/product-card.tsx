import Link from "next/link";
import type { StorefrontProduct } from "@/lib/store-api";
import { AddToCartButton } from "./product-actions";

export function ProductCard({ product, index = 0 }: { product: StorefrontProduct; index?: number }) {
  return (
    <article className="product-card" style={{ animationDelay: `${Math.min(index, 8) * 45}ms` }}>
      <Link className="product-card-art" href={`/shop/${product.slug}`}>
        {product.image_url ? <img src={product.image_url} alt={product.name} loading="lazy" /> : <div className={`art-placeholder art-tone-${index % 4}`}><span>{product.category_name}</span><strong>{product.name}</strong><small>{product.sku}</small></div>}
        <span className="stock-chip">{product.in_stock ? "Available" : "Sold out"}</span>
      </Link>
      <div className="product-card-meta">
        <div><p className="eyebrow">{product.category_name}</p><Link href={`/shop/${product.slug}`} className="product-name">{product.name}</Link></div>
        <strong className="product-price">{product.currency} {Number(product.price).toLocaleString("en-BD")}</strong>
      </div>
      <AddToCartButton product={product} compact />
    </article>
  );
}
