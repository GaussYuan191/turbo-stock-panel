import { PageHeader } from '@/components/PageHeader'
import { AuctionScanCard } from '@/custom/auction-scan/AuctionScanCard'
import { openStockPreview } from '@/extensions/stockPreview'

export default function MorningAuction() {
  return <section className="flex h-full min-h-0 flex-col bg-base">
    <PageHeader title="早盘集合竞价" subtitle="查看 09:25 竞价快照及历史扫描记录" />
    <div className="min-h-0 flex-1 overflow-auto p-5">
      <AuctionScanCard onOpenStock={(symbol, name, navList) => openStockPreview({ symbol, name, navList })} />
    </div>
  </section>
}
